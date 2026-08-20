import pandas as pd
from docx import Document
import re

excel_path = r'c:\Users\Agentassist\Downloads\agent-doc\docs\Drop1-Final Consolidated US 5.xlsx'
df = pd.read_excel(excel_path, sheet_name='Drop1-US')

def clean_feature_name(f):
    if pd.isna(f): return ''
    f = f.split('//')[-1].replace('_', ' ')
    if 'Search Criteria' in f: return 'Search Criteria/Offer Search'
    if 'Display offers' in f: return 'Display list of Offers & Content'
    if 'Terms' in f and 'Fare Rules' in f: return 'Terms & Conditions/Fare Rules'
    if 'Select Offer' in f: return 'Select Offer'
    if 'Passenger Information details' in f: return 'Passenger Information Details'
    if 'Fair Breakdown' in f: return 'Fare Breakdown'
    if 'Only order creation without payment' in f: return 'Order Creation without Payment'
    if 'Search ancillaries' in f: return 'Search Ancillaries'
    if 'Display' in f and 'Select Ancillary' in f: return 'Display & Select Ancillary'
    if 'Ancillary  Seatmap' in f: return 'Ancillary Seatmap'
    if 'Integrate with CRM Platfom' in f: return 'Integrate with CRM Platform'
    if 'New ARD SCUI' in f: return 'Integrate with ARD Web'
    return f.strip()

stories_by_feature = {}
for _, row in df.iterrows():
    f = clean_feature_name(row['Feature'])
    if not f: continue
    if f not in stories_by_feature:
        stories_by_feature[f] = []
    
    title = str(row['Title']) if not pd.isna(row['Title']) else ''
    us = str(row['UserStory']) if not pd.isna(row['UserStory']) else ''
    ac = str(row['Acceptance Criteria']) if not pd.isna(row['Acceptance Criteria']) else ''
    
    stories_by_feature[f].append({
        'title': title,
        'us': us,
        'ac': ac
    })

doc_path = r'c:\Users\Agentassist\Downloads\agent-doc\docs\SCUI_Release_Notes_v1.0 (1).docx'
doc = Document(doc_path)

for i in range(len(doc.paragraphs)-1, -1, -1):
    p = doc.paragraphs[i]
    if p.style.name == 'Heading 4' and p.text.strip() == 'Functional description':
        parent_feature = None
        for j in range(i, -1, -1):
            if doc.paragraphs[j].style.name == 'Heading 3':
                parent_feature = doc.paragraphs[j].text.strip()
                break
        
        if parent_feature and parent_feature in stories_by_feature:
            stories = stories_by_feature[parent_feature]
            if i + 1 < len(doc.paragraphs):
                target_p = doc.paragraphs[i+1]
            else:
                target_p = None
                
            for story in stories:
                if target_p:
                    t_p = target_p.insert_paragraph_before(story['title'])
                    t_p.style = 'Heading 5'
                    if t_p.runs: t_p.runs[0].bold = True
                    
                    us_p = target_p.insert_paragraph_before(story['us'])
                    us_p.style = 'Normal'
                    
                    target_p.insert_paragraph_before('Acceptance Criteria:')
                    
                    ac_p = target_p.insert_paragraph_before(story['ac'])
                    ac_p.style = 'List Bullet'
                else:
                    doc.add_heading(story['title'], level=5)
                    doc.add_paragraph(story['us'])
                    doc.add_paragraph('Acceptance Criteria:')
                    doc.add_paragraph(story['ac'], style='List Bullet')
                    
            del stories_by_feature[parent_feature]

doc.save(r'c:\Users\Agentassist\Downloads\agent-doc\docs\Updated_SCUI_Release_Notes.docx')
