import os
import docx
from typing import List, Dict, Any

def extract_images_from_docx(docx_path: str) -> List[Dict[str, Any]]:
    """
    Extract embedded images from a docx file and save them to data/doc_images/<filename>/.
    Returns a list of extracted image paths with their approximate positions.
    """
    if not os.path.exists(docx_path):
        return []

    try:
        doc = docx.Document(docx_path)
    except Exception:
        return []

    base_name = os.path.basename(docx_path)
    
    # Setup output directory
    data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data")
    out_dir = os.path.join(data_dir, "doc_images", base_name)
    os.makedirs(out_dir, exist_ok=True)
    
    extracted_images = []
    
    for p_idx, paragraph in enumerate(doc.paragraphs):
        p_xml = paragraph._element
        
        # The namespace for drawing is usually 'http://schemas.openxmlformats.org/drawingml/2006/main'
        blips = p_xml.xpath('.//a:blip')
        
        for blip in blips:
            rId = blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
            if rId and rId in doc.part.related_parts:
                image_part = doc.part.related_parts[rId]
                image_bytes = image_part.blob
                
                ext = "png"
                if image_part.content_type == "image/jpeg":
                    ext = "jpg"
                elif image_part.content_type == "image/png":
                    ext = "png"
                elif image_part.content_type == "image/gif":
                    ext = "gif"
                
                img_filename = f"img_p{p_idx}_{rId}.{ext}"
                img_path = os.path.join(out_dir, img_filename)
                
                with open(img_path, "wb") as f:
                    f.write(image_bytes)
                    
                extracted_images.append({
                    "path": img_path,
                    "paragraph_index": p_idx
                })

    return extracted_images
