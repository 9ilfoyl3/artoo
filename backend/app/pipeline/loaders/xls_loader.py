from app.pipeline.loaders.excel_loader import ExcelLoader


class XlsLoader(ExcelLoader):
    """处理 .xls 文件的加载器。"""

    file_type = "xls"
