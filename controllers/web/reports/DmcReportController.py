import io
from datetime import datetime
from urllib.parse import quote

import pandas as pd
import requests
from pandas import DataFrame, ExcelWriter
from sqlalchemy.ext.asyncio import async_sessionmaker

from controllers.abstract_file_generator_controller import AbstractFileGeneratorController
from dao.samo.country_dao import get_state_name_by_id
from dao.samo.message_dao import get_claims_first_message, get_claims_hotel_details, get_claims_by_period_and_state
from dao.samo.partner_dao import get_partner_name_by_id
from database.sessions import KOMPAS_SESSION_FACTORY
from sub_app.msal_app import office_msal_app
from utils.msal_token_provider import MsalTokenProvider

office_token_provider = MsalTokenProvider(
    app=office_msal_app,
    scopes=["https://graph.microsoft.com/.default"],
    cache_file="tokens/office_token.json",
    expiry_buffer=300,
)


MONTHS_RU = [
    "", "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december"
]


class DmcReportController(AbstractFileGeneratorController):
    async def _streaming_run(self):
        pass

    def __init__(
            self,
            country_inc,
            dmc_partner_inc,
            date_period1,
            date_period2,
            file_path: str,
            download_id,
            country_name,
            dmc_partner_name
    ):
        self.session_factory: async_sessionmaker = None
        self.country_inc = country_inc
        self.dmc_partner_inc = dmc_partner_inc
        self.country_name = country_name
        self.dmc_partner_name = dmc_partner_name
        self.date_periods = [
            date_period1,
            date_period2
        ]
        self.engine = None
        self.file_path = file_path
        self.complaints_dataframe = None
        self.download_id = download_id

    def set_session(self, session_factory):
        self.session_factory = session_factory

    async def dispose_engine(self):
        if self.engine:
            await self.engine.dispose()

    def GET(self, session: requests.Session, url: str):
        r = session.get(url, allow_redirects=False)
        try:
            r.raise_for_status()
        except requests.HTTPError:
            print("=== DEBUG ===")
            print("URL   :", r.url)
            print("CODE  :", r.status_code)
            print("RESP  :", r.text)
            print("=========")
            raise
        return r.json()

    async def get_complaints_dataframe(self):
        token = office_token_provider.get_token()
        PATH_SEGMENTS = ["Quality internal", "Обращения и рекламации", "Рекламации. Еженедельно с 01.10.2024.xlsx"]
        HOSTNAME = "kompastourcom.sharepoint.com"  # ваш tenant хост
        SITE_SHORT = "QualityDep-QualityDEpinternal"  # короткое имя сайта (как в URL после /sites/)
        SHEET_NAME = "Жалобы общие"

        sess = requests.Session()
        sess.headers.update({"Authorization": "Bearer " + token})

        site = self.GET(sess,
                        f"https://graph.microsoft.com/v1.0/sites/{HOSTNAME}:/sites/{SITE_SHORT}?$select=id,webUrl")
        site_id = site["id"]

        path_in_library = "/" + "/".join(quote(seg) for seg in PATH_SEGMENTS)
        item = self.GET(sess, f"https://graph.microsoft.com/v1.0/sites/{site_id}/drive/root:{path_in_library}")

        download_url = item["@microsoft.graph.downloadUrl"]  # это pre-signed ссылка; заголовок Authorization НЕ НУЖЕН
        bin_xlsx = requests.get(download_url)
        bin_xlsx.raise_for_status()
        df = pd.read_excel(io.BytesIO(bin_xlsx.content), sheet_name=SHEET_NAME)
        self.complaints_dataframe = df

    async def change_target_row_position(self, df, col_to_match, value_to_move):
        idx = df.index[df[col_to_match] == value_to_move][0]

        new_order = [idx] + [i for i in df.index if i != idx]

        return df.loc[new_order]

    async def format_date_range_str(self, dates: tuple[str, str]) -> str:
        start = datetime.strptime(dates[0], "%Y-%m-%d").date()
        end = datetime.strptime(dates[1], "%Y-%m-%d").date()

        if start.year == end.year and start.month == end.month:
            return f"{MONTHS_RU[start.month]} {start.year}"
        elif start.year == end.year:
            return f"{start.day} {MONTHS_RU[start.month]} - {end.day} {MONTHS_RU[end.month]} {start.year}"
        else:
            return f"{start.day} {MONTHS_RU[start.month]} {start.year} - {end.day} {MONTHS_RU[end.month]} {end.year}"

    async def generate_general_info_df(
            self,
            message_list,
            hotel_list,
            solution_df
    ):
        complaints_messages_df = pd.DataFrame(message_list, columns=['text', 'claim', 'adate'])
        complaints_hotels_df = pd.DataFrame(hotel_list, columns=['claim', 'order_inc', 'hotel_inc', 'name'])
        resulted_df = solution_df.merge(
            complaints_messages_df,
            on='claim',
            how="left"
        )

        resulted_df = resulted_df.merge(
            complaints_hotels_df,
            on='claim',
            how="left"
        )
        resulted_df = resulted_df[["name", "claim", "Категория", "text", "Описание решения"]]
        resulted_df.rename(columns={'name': 'Название отеля'}, inplace=True)
        resulted_df.rename(columns={'claim': 'ID заявки'}, inplace=True)
        resulted_df.rename(columns={'text': 'Жалобa Самотур'}, inplace=True)
        return resulted_df

    async def generate_complaint_solution_df(self, basic_df):
        result_df = basic_df[
            ['''номер заявки \nсамо''', 'Описание решения', 'Категория']]
        result_df.rename(columns={'''номер заявки \nсамо''': 'claim'}, inplace=True)

        return result_df

    async def sdefgsdf(
            self,
            complaints_df,
            complaints_by_partner
    ):
        complaints_solution_df = await self.generate_complaint_solution_df(complaints_by_partner)

        complaints_count_by_partner_df: DataFrame = complaints_df.groupby('партнер').size().reset_index(name='count1')
        complaints_count_by_partner_df.rename(columns={'партнер': 'partner'}, inplace=True)

        complaints_claim_id_list = complaints_by_partner['''номер заявки \nсамо'''].values.tolist()

        complaints_claim_id_list = [value for value in complaints_claim_id_list if
                                    value != 0 and isinstance(value, int)]

        return complaints_solution_df, complaints_count_by_partner_df, complaints_claim_id_list

    async def generate_data(self):

        self.complaints_dataframe['дата обращения'] = pd.to_datetime(self.complaints_dataframe['дата обращения'], dayfirst=True)

        complaints_df = self.complaints_dataframe[self.complaints_dataframe['Жалоба/Обращение'] == 'Жалоба']
        complaints_df = complaints_df[complaints_df['страна/ \nотдел'] == self.country_name]

        date_mask_1 = (complaints_df['дата обращения'] >= pd.Timestamp(self.date_periods[0][0])) & (
                complaints_df['дата обращения'] <= pd.Timestamp(self.date_periods[0][1]))
        date_mask_2 = (complaints_df['дата обращения'] >= pd.Timestamp(self.date_periods[1][0])) & (
                complaints_df['дата обращения'] <= pd.Timestamp(self.date_periods[1][1]))

        complaints_df_p1: DataFrame = complaints_df.loc[date_mask_1]
        complaints_df_p2: DataFrame = complaints_df.loc[date_mask_2]

        complaints_by_partner_p1 = complaints_df_p1[
            complaints_df_p1["партнер"] == self.dmc_partner_name]
        complaints_by_partner_p2 = complaints_df_p2[
            complaints_df_p2["партнер"] == self.dmc_partner_name]

        formated_date_str_p1 = await self.format_date_range_str(self.date_periods[0])
        formated_date_str_p2 = await self.format_date_range_str(self.date_periods[1])

        chart_dfs = {
            f'{formated_date_str_p1} by Детальная категория': complaints_by_partner_p1.groupby(
                'Суть вопроса').size().pipe(lambda s: s / s.sum()).reset_index(name='count'),
            f'{formated_date_str_p1} by Общая категория': complaints_by_partner_p1.groupby('Категория').size().pipe(
                lambda s: s / s.sum()).reset_index(name='count'),
            f'{formated_date_str_p2} by Детальная категория': complaints_by_partner_p2.groupby(
                'Суть вопроса').size().pipe(lambda s: s / s.sum()).reset_index(name='count'),
            f'{formated_date_str_p2} by Общая категория': complaints_by_partner_p2.groupby('Категория').size().pipe(
                lambda s: s / s.sum()).reset_index(name='count'),
        }

        complaints_solution_df_p1, complaints_count_by_partner_df_p1, complaints_claim_id_list_p1 = await self.sdefgsdf(
            complaints_df_p1,
            complaints_by_partner_p1
        )

        complaints_solution_df_p2, complaints_count_by_partner_df_p2, complaints_claim_id_list_p2 = await self.sdefgsdf(
            complaints_df_p2,
            complaints_by_partner_p2
        )

        try:
            async with KOMPAS_SESSION_FACTORY() as session:

                complaints_messages_p1 = await get_claims_first_message(session, complaints_claim_id_list_p1)
                complaints_hotels_p1 = await get_claims_hotel_details(session, complaints_claim_id_list_p1)

                complaints_messages_p2 = await get_claims_first_message(session, complaints_claim_id_list_p2)
                complaints_hotels_p2 = await get_claims_hotel_details(session, complaints_claim_id_list_p2)

                claim_list_p1 = await get_claims_by_period_and_state(session, self.date_periods[0], self.country_inc)
                claim_list_p2 = await get_claims_by_period_and_state(session, self.date_periods[1], self.country_inc)

        except Exception as e:
            print(e)
            raise e

        general_info_df_p1 = await self.generate_general_info_df(
            message_list=complaints_messages_p1,
            hotel_list=complaints_hotels_p1,
            solution_df=complaints_solution_df_p1
        )
        general_info_df_p2 = await self.generate_general_info_df(
            message_list=complaints_messages_p2,
            hotel_list=complaints_hotels_p2,
            solution_df=complaints_solution_df_p2
        )

        ################ p1 ################
        claim_list_by_state_df_p1 = pd.DataFrame(claim_list_p1, columns=['partner', 'count2'])
        claim_list_by_state_df_p1_finale = complaints_count_by_partner_df_p1.merge(
            claim_list_by_state_df_p1,
            on='partner',
            how="left"
        )
        claim_list_by_state_df_p1_finale = await self.change_target_row_position(claim_list_by_state_df_p1_finale,
                                                                                 'partner',
                                                                                 self.dmc_partner_name)
        claim_list_by_state_df_p1_finale["Complaints, %"] = (
                (claim_list_by_state_df_p1_finale['count1'] /
                 claim_list_by_state_df_p1_finale['count2'] * 100)
                .round(2)
                .astype(str) + '%'
        )

        claim_list_by_state_df_p1_finale = claim_list_by_state_df_p1_finale[["partner", "Complaints, %"]]

        ####################################

        ################ p2 ################
        claim_list_by_state_df_p2 = pd.DataFrame(claim_list_p2, columns=['partner', 'count2'])
        claim_list_by_state_df_p2_finale = complaints_count_by_partner_df_p2.merge(
            claim_list_by_state_df_p2,
            on='partner',
            how="left"
        )
        claim_list_by_state_df_p2_finale = await self.change_target_row_position(claim_list_by_state_df_p2_finale, 'partner',
                                                                      self.dmc_partner_name)
        claim_list_by_state_df_p2_finale["Complaints, %"] = (
                (claim_list_by_state_df_p2_finale['count1'] /
                 claim_list_by_state_df_p2_finale['count2'] * 100)
                .round(2)
                .astype(str) + '%'
        )

        claim_list_by_state_df_p2_finale = claim_list_by_state_df_p2_finale[["partner", "Complaints, %"]]

        ####################################

        claim_list_by_state_df_finale = claim_list_by_state_df_p1_finale.merge(
            claim_list_by_state_df_p2_finale,
            on='partner',
            how="left"
        )
        claim_list_by_state_df_finale.at[
            claim_list_by_state_df_finale.index[1], claim_list_by_state_df_finale.columns[0]] = '**** DMC Partner'
        claim_list_by_state_df_finale.at[
            claim_list_by_state_df_finale.index[2], claim_list_by_state_df_finale.columns[0]] = '**** DMC Partner'
        claim_list_by_state_df_finale: DataFrame = claim_list_by_state_df_finale.head(3)
        claim_list_by_state_df_finale.rename(columns={'Complaints, %_x': f'{formated_date_str_p1}'},
                                             inplace=True)
        claim_list_by_state_df_finale.rename(
            columns={'Complaints, %_y': f'{formated_date_str_p2}'}, inplace=True)

        return chart_dfs, general_info_df_p1, general_info_df_p2, claim_list_by_state_df_finale

    async def format_excel_table(
            self,
            writer: ExcelWriter,
            dataframe: DataFrame,
            sheet_name: str
    ) -> None:
        worksheet = writer.sheets[sheet_name]

        (max_row, max_col) = dataframe.shape

        worksheet.set_column(0, max_col - 1, 20)
        wrap_format = writer.book.add_format({'text_wrap': True})
        worksheet.set_column(3, 3, 50, wrap_format)
        worksheet.set_column(4, 4, 50, wrap_format)

    async def generate_dmc_report(
            self,
            chart_dfs,
            general_info_df_p1,
            general_info_df_p2,
            claim_list_by_state_df_finale
    ):
        colors = [
            'red'
            , 'yellow'
            , 'purple'
            , 'blue'
        ]
        try:
            with pd.ExcelWriter(self.file_path, engine='xlsxwriter') as writer:
                summary_sheet = 'Summary'
                start_row = 5
                row_offset = 5
                first_key, first_df = list(chart_dfs.items())[0]
                col_offset = first_df.shape[1] + 1
                index = 0
                color_index = 0
                claim_list_by_state_df_finale.to_excel(writer, startcol=0, sheet_name=summary_sheet,
                                                       index=False)
                for name, df in chart_dfs.items():
                    df.to_excel(writer, sheet_name=summary_sheet, startrow=start_row, index=False)
                    worksheet = writer.sheets[summary_sheet]
                    fmt = writer.book.add_format({'num_format': '0.0%'})

                    col_idx = df.columns.get_loc('count')
                    worksheet.set_column(col_idx, col_idx, 12, fmt)

                    header_format = writer.book.add_format({
                        'bold': True,
                        'text_wrap': True,
                        'align': 'center',
                        'valign': 'vcenter',
                        'fg_color': colors[color_index],
                        'border': 1
                    })

                    for col_num, value in enumerate(df.columns.values):
                        worksheet.write(start_row, col_num, value, header_format)

                    chart = writer.book.add_chart({'type': 'pie'})

                    max_row = start_row + len(df)

                    chart.add_series({
                        'name': name,
                        'categories': [summary_sheet, start_row + 1, 0, max_row, 0],
                        'values': [summary_sheet, start_row + 1, 1, max_row, 1],
                        'data_labels': {
                            'percentage': True,
                            'leader_lines': True,
                        }
                    })
                    chart.set_title({
                        'name': name,
                        'name_font': {
                            'bold': True,
                            'color': colors[color_index],
                            'size': 14
                        }
                    })

                    worksheet.insert_chart(row_offset, col_offset, chart)
                    if index % 2 == 0:
                        col_offset += 10
                    else:
                        col_offset = first_df.shape[1] + 1
                        row_offset += 18
                    index += 1
                    start_row += len(df) + 3
                    color_index += 1

                general_info_p2_sheet_name = 'Statistic'
                general_info_df_p2.to_excel(writer, sheet_name=general_info_p2_sheet_name, index=False)
                await self.format_excel_table(
                    writer=writer,
                    dataframe=general_info_df_p2,
                    sheet_name=general_info_p2_sheet_name
                )

        except Exception as e:
            raise e

    async def _run(self):
        try:
            await self.get_complaints_dataframe()
            chart_dfs, general_info_df_p1, general_info_df_p2, claim_list_by_state_df_finale = await self.generate_data()
            await self.generate_dmc_report(
                chart_dfs=chart_dfs,
                general_info_df_p1=general_info_df_p1,
                general_info_df_p2=general_info_df_p2,
                claim_list_by_state_df_finale=claim_list_by_state_df_finale
            )
        except Exception as e:
            raise e
