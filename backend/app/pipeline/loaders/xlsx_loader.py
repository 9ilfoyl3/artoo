from app.pipeline.loaders.excel_loader import ExcelLoader


class XlsxLoader(ExcelLoader):
    """处理 .xlsx 文件的加载器。"""

    file_type = "xlsx"
