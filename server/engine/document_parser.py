import os
import pdfplumber
import docx
import markdown
from typing import Dict, Any

class DocumentParser:
    @staticmethod
    def parse(filepath: str, filename: str) -> Dict[str, Any]:
        _, ext = os.path.splitext(filename)
        ext = ext.lower()
        
        if ext == '.pdf':
            return DocumentParser._parse_pdf(filepath, filename)
        elif ext == '.docx':
            return DocumentParser._parse_docx(filepath, filename)
        elif ext in ['.txt', '.md']:
            return DocumentParser._parse_txt(filepath, filename)
        else:
            raise ValueError(f"Unsupported file type: {ext}")

    @staticmethod
    def _parse_pdf(filepath: str, filename: str) -> Dict[str, Any]:
        text_content = ""
        pages = []
        word_count = 0
        
        with pdfplumber.open(filepath) as pdf:
            for page_num, page in enumerate(pdf.pages, 1):
                page_text = page.extract_text() or ""
                text_content += page_text + "\n"
                pages.append({"page_num": page_num, "text": page_text})
                word_count += len(page_text.split())
                
        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": "pdf",
                "page_count": len(pages),
                "word_count": word_count,
                "pages": pages
            }
        }

    @staticmethod
    def _parse_docx(filepath: str, filename: str) -> Dict[str, Any]:
        doc = docx.Document(filepath)
        text_content = "\n".join([para.text for para in doc.paragraphs])
        word_count = len(text_content.split())
        
        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": "docx",
                "page_count": 1,
                "word_count": word_count,
                "pages": [{"page_num": 1, "text": text_content}]
            }
        }

    @staticmethod
    def _parse_txt(filepath: str, filename: str) -> Dict[str, Any]:
        with open(filepath, 'r', encoding='utf-8') as f:
            text_content = f.read()
            
        word_count = len(text_content.split())
        file_type = "markdown" if filename.endswith('.md') else "txt"
        
        return {
            "text": text_content,
            "metadata": {
                "filename": filename,
                "file_type": file_type,
                "page_count": 1,
                "word_count": word_count,
                "pages": [{"page_num": 1, "text": text_content}]
            }
        }
