"""Placeholder loader for document formats that are parsed by a whole-document OCR provider."""

import os

from app.pipeline.loader import BaseLoader, LoadResult


class DocumentOCRLoader(BaseLoader):
    """Return empty text so the pipeline sends the original document to OCR."""

    SUPPORTED_EXTENSIONS = {
        ".html", ".htm", ".mhtml", ".epub", ".ofd",
        ".odt", ".ods", ".odp", ".odg",
    }

    def load(self, file_path: str) -> LoadResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持的文件类型: {ext}")
        return LoadResult(
            content="",
            metadata={
                "filename": os.path.basename(file_path),
                "file_type": ext.lstrip("."),
                "file_size": os.path.getsize(file_path),
            },
        )
