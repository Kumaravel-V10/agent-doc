"""
SCUI Release Notes v2.0 Generator
===================================
Generates a professional, client-ready DOCX release notes document for
TCS AgentAssist / Service Center UI (SCUI) — an airline industry
Offer & Order management platform.

Uses the existing v1.0 release notes as a formatting template and
incorporates all user stories from the Drop1 Excel spreadsheet.

Output: docs/SCUI_Release_Notes_v2.0.docx
"""

import os
import sys
import copy
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
import docx
from docx import Document
from docx.shared import Inches, Pt, Cm, Emu, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn, nsdecls
from docx.oxml import parse_xml

# ─────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DOCX = os.path.join(BASE_DIR, "docs", "SCUI_Release_Notes_v1.0 (1).docx")
EXCEL_PATH = os.path.join(BASE_DIR, "docs", "Drop1-Final Consolidated US 5.xlsx")
PTR_EXCEL_PATH = os.path.join(BASE_DIR, "docs", "PTR list.xlsx")
IMAGES_DIR = os.path.join(BASE_DIR, "data", "doc_images", "SCUI_Release_Notes_v1.0 (1).docx")
OUTPUT_PATH = os.path.join(BASE_DIR, "docs", "SCUI_Release_Notes_v2.0.docx")

# ─────────────────────────────────────────────────────────────
# Colour constants (TCS brand)
# ─────────────────────────────────────────────────────────────
TCS_PURPLE = RGBColor(0x6A, 0x0D, 0xAD)
TCS_DARK_BLUE = RGBColor(0x1B, 0x2A, 0x4A)
HEADER_BG = "1B2A4A"
TABLE_HEADER_BG = "1B2A4A"
TABLE_ALT_BG = "F2F2F2"
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BLACK = RGBColor(0x00, 0x00, 0x00)


# ─────────────────────────────────────────────────────────────
# Helper: set table cell shading
# ─────────────────────────────────────────────────────────────
def set_cell_shading(cell, color_hex: str):
    """Apply background shading to a table cell."""
    shading_elm = parse_xml(
        f'<w:shd {nsdecls("w")} w:fill="{color_hex}" w:val="clear"/>'
    )
    cell._tc.get_or_add_tcPr().append(shading_elm)


def set_cell_text(cell, text: str, bold: bool = False, font_size: int = 10,
                  color: RGBColor = None, alignment=None):
    """Set cell text with formatting."""
    cell.text = ""
    p = cell.paragraphs[0]
    if alignment:
        p.alignment = alignment
    run = p.add_run(text)
    run.bold = bold
    run.font.size = Pt(font_size)
    if color:
        run.font.color.rgb = color
    run.font.name = "Calibri"


def set_cell_borders(table):
    """Add borders to all cells in the table."""
    tbl = table._tbl
    tblPr = tbl.tblPr if tbl.tblPr is not None else parse_xml(f'<w:tblPr {nsdecls("w")}/>')
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '  <w:top w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '  <w:left w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '  <w:bottom w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '  <w:right w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="CCCCCC"/>'
        '</w:tblBorders>'
    )
    tblPr.append(borders)


# ─────────────────────────────────────────────────────────────
# Read user stories from Excel
# ─────────────────────────────────────────────────────────────
def read_user_stories(excel_path: str) -> Dict[str, List[Dict[str, str]]]:
    """Read user stories from the Drop1-US sheet, grouped by feature."""
    wb = openpyxl.load_workbook(excel_path)
    ws = wb["Drop1-US"]

    stories_by_feature: Dict[str, List[Dict[str, str]]] = {}

    for r in range(2, ws.max_row + 1):
        story_id = str(ws.cell(r, 1).value or "").strip()
        if not story_id or story_id == "None":
            continue
        if story_id.startswith("Increment"):
            continue

        increment = str(ws.cell(r, 2).value or "").strip()
        title = str(ws.cell(r, 3).value or "").strip()
        user_story = str(ws.cell(r, 4).value or "").strip()
        biz_value = str(ws.cell(r, 5).value or "").strip()
        acceptance = str(ws.cell(r, 6).value or "").strip()
        feature = str(ws.cell(r, 7).value or "").strip()

        story = {
            "id": story_id,
            "increment": increment,
            "title": title,
            "user_story": user_story,
            "business_value": biz_value,
            "acceptance_criteria": acceptance,
            "feature": feature,
        }

        if feature not in stories_by_feature:
            stories_by_feature[feature] = []
        stories_by_feature[feature].append(story)

    wb.close()
    return stories_by_feature


def read_overview(excel_path: str) -> List[Dict[str, str]]:
    """Read the feature overview from the Overview sheet."""
    wb = openpyxl.load_workbook(excel_path)
    ws = wb["Drop1-Overview "]

    features = []
    for r in range(3, ws.max_row + 1):
        rfp = str(ws.cell(r, 1).value or "").strip()
        amadeus = str(ws.cell(r, 2).value or "").strip()
        topic = str(ws.cell(r, 3).value or "").strip()
        note = str(ws.cell(r, 4).value or "").strip()

        if rfp and topic and not rfp.startswith("RFP") and not rfp.startswith("Increment"):
            features.append({
                "rfp": rfp,
                "amadeus": amadeus,
                "topic": topic.replace("_", " "),
                "note": note,
            })

    wb.close()
    return features


def read_ptr_list(ptr_excel_path: str) -> Dict[str, List[Dict[str, str]]]:
    """Read PTR list and categorize into 4 sections.

    Returns a dict with keys:
        - 'additional_changes': PTRs where "New changes" == "Yes" (title only)
        - 'active_ptrs': PTRs with Status in (Dev In-progress, Fixed-Ready To retest, New, Pending-Amadeus)
        - 'moved_to_next_release': PTRs with Status == "Moved to BA2"
        - 'backlog': PTRs with Status == "Backlog"
    """
    wb = openpyxl.load_workbook(ptr_excel_path)
    ws = wb["Sheet1"]

    result = {
        "additional_changes": [],
        "active_ptrs": [],
        "moved_to_next_release": [],
        "backlog": [],
    }

    active_statuses = {"Dev In-progress", "Fixed-Ready To retest", "New", "Pending-Amadeus"}

    for r in range(2, ws.max_row + 1):
        ptr_num = str(ws.cell(r, 1).value or "").strip()
        title = str(ws.cell(r, 2).value or "").strip()
        status = str(ws.cell(r, 3).value or "").strip()
        new_changes = str(ws.cell(r, 4).value or "").strip()

        if not ptr_num or ptr_num == "None":
            continue

        entry = {"ptr": ptr_num, "title": title, "status": status}

        # Additional Changes: "New changes" column == "Yes"
        if new_changes.lower() == "yes":
            result["additional_changes"].append(entry)

        # Active PTRs
        if status in active_statuses:
            result["active_ptrs"].append(entry)

        # Moved to Next Release
        if status == "Moved to BA2":
            result["moved_to_next_release"].append(entry)

        # Backlog
        if status == "Backlog":
            result["backlog"].append(entry)

    wb.close()
    return result


# ─────────────────────────────────────────────────────────────
# Feature definitions (content for each feature section)
# ─────────────────────────────────────────────────────────────

FEATURE_SECTIONS = [
    {
        "module": "Create Order",
        "name": "Search Criteria/Offer Search",
        "feature_key": "F1.1 - SC_F2_1//Search Criteria_Offer Search",
        "activation": "This feature will be activated by default by TCS.",
        "config_items": [
            "Origin & Destination",
            "Fare families per cabin types",
            "Trip types (One Way, Return)",
            "PoS/Market",
            "CFF (Corporate Fares)",
            "Frequent flyer program",
            "Language",
            "Currency",
            "Operating carriers",
            "Shopping types",
            "PTC with age range",
            "PTC with discount code",
            "Number of passengers count",
        ],
        "config_description": "The following criteria can be configured through admin console pertaining to Search Criteria:",
        "benefits": [
            "Offering customers flights from various O&Ds, giving them flexibility to choose from parameters such as currency, language, PTC, trip type, cabin, FFP, and corporate fare codes",
            "Airline-configurable search parameters ensuring compliance with business rules and market-specific requirements",
            "Support for multiple passenger types (ADT, CHD, INF) with airline-specific age ranges and validation",
            "Flexible trip type support including One Way and Return journeys with proper date validation",
        ],
        "description": "The Search Panel is the interface for agents to search for flight offers based on configurable criteria such as trip type, origin/destination, travel dates, cabin class, passenger types, and promotional codes. The system validates that both origin and destination are present in airline-configured lists, supports search for all cabin classes marked by the airline, and validates passenger count combinations (ADT+CHD ≤ 9, INF ≤ ADT). The search supports airline-specific fare families per cabin type and configurable trip types. When all mandatory criteria are entered and validated, the system conducts the search and retrieves flight offers matching the specified criteria.",
        "image": "img_b61_0_rId16.png",
        "image_caption": "Figure 1: Panel for Offer Search/Search Criteria",
    },
    {
        "module": "Create Order",
        "name": "Display list of Offers & Content",
        "feature_key": "F1.2 - SC_F2_2//Display_offers",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Agents can view comprehensive offer results matching search criteria with full itinerary details",
            "Advanced filtering and sorting capabilities (by cabin, stop, price, time window, duration, fare family) for efficient offer comparison",
            "Clear visibility of flight details including departure/arrival times, duration, stops, operating carrier, and pricing per fare family",
            "Real-time offer availability with fare breakdown per bound for transparent pricing communication",
        ],
        "description": "When all mandatory criteria in the Offer Search Panel are entered and validated, the system conducts the search. The system retrieves flight offers matching the specified criteria and displays them in a structured list. Each offer shows itinerary-level information including O&D, departure/arrival times, duration, number of stops, operating carrier, and pricing per cabin/fare family. Agents can filter offers by cabin, stop, price, time window, duration, and fare family, and sort results by best match, price, or duration. The offer list supports bound-level display for return journeys.",
        "image": "img_b73_0_rId17.png",
        "image_caption": "Figure 2: Displaying of offers",
    },
    {
        "module": "Create Order",
        "name": "Terms & Conditions/Fare Rules",
        "feature_key": "F1.25 - SC_F2_33",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Clear communication of fare rules helps agents accurately inform customers about change, cancellation, and refund policies",
            "Comprehensive T&Cs per bound enable informed booking decisions reducing post-booking disputes",
            "PTC-specific terms ensure passengers receive accurate fare rules applicable to their passenger type",
            "Transparent baggage allowance visibility eliminates confusion about included versus add-on services",
        ],
        "description": "If Offers pertaining to search criteria are found, then the list of Terms & Conditions is presented to the agent which includes: Change policies and penalties, Refund and cancellation policies, No Show Policy, Baggage Allowance, and other restrictions. Terms & Conditions vary per PTC (Passenger Type Code). Agents can review fare rules before offer selection to ensure customers understand the terms associated with their chosen flight offer.",
    },
    {
        "module": "Create Order",
        "name": "Select Offer",
        "feature_key": "F1.3 - SC_F2_3",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Accurate booking decisions by reviewing itinerary and fare details before checkout",
            "Better customer outcomes by quickly replacing offers based on customer instructions",
            "Faster, cleaner workflows by discarding unwanted offers in real time",
            "Cart-based offer management enabling multi-segment booking composition",
        ],
        "description": "The Select Offer functionality allows agents to select one or more flight offers from the search results and add them to a shopping cart. Agents can review the selected itinerary, compare offers, and replace or discard offers as needed based on customer preferences. The cart provides a consolidated view of all selected offers with total pricing before proceeding to passenger information entry. For return journeys, agents select offers bound-by-bound, with the system maintaining the complete itinerary context.",
    },
    {
        "module": "Create Order",
        "name": "Passenger Information Details",
        "feature_key": "F1.10 - SC_F2_10//Passenger_Information_details_(Contact,_Na",
        "activation": "This feature will be activated by default by TCS.",
        "config_items": [
            "Passenger title options",
            "Gender options",
            "Contact information categories and types",
            "Country code list for phone numbers",
            "Frequent flyer program list",
            "PTC-specific mandatory fields",
        ],
        "config_description": "The following passenger information fields can be configured through the admin console:",
        "benefits": [
            "Streamlined passenger data entry with configurable fields for each PTC (Adult, Child, Infant)",
            "Automatic infant-to-adult association ensuring regulatory compliance for bookings with infants",
            "Flexible contact information management supporting multiple contact types (mobile, email, landline)",
            "Loyalty program integration enabling frequent flyer number capture during booking",
            "Real-time validation of mandatory fields preventing incomplete passenger records",
        ],
        "description": "The Passenger Information module captures essential details for all passengers in the booking. For each passenger, the system collects: Title, First Name, Last Name, Gender, Date of Birth, Loyalty Program, and Member ID. Contact information includes Category, Purpose, Contact Type, Country Code, Contact Number, and Email. The system enforces PTC-specific validation rules — for example, infant passengers must be associated with an adult passenger. All mandatory fields are marked with asterisks and validated before the agent can proceed to the next step.",
        "image": "img_b118_0_rId18.png",
        "image_caption": "Figure 3: Passenger Information Details",
    },
    {
        "module": "Create Order",
        "name": "Fare Breakdown",
        "feature_key": "F1.7 - SC_F2_7//Fair Breakdown",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Full pricing transparency with clear visibility of total fare, base fare, taxes, and surcharges",
            "Per-passenger fare breakdown enabling agents to explain pricing to individual travelers",
            "Discount and promotional code application visibility for accurate pricing communication",
            "Real-time fare recalculation when offers or ancillaries are modified in the cart",
        ],
        "description": "The Fare Breakdown feature provides agents with a detailed and transparent view of the total order cost. The fare summary displays the total price including base fare, taxes, fees, and surcharges broken down per passenger type. When ancillaries and seats are added, the fare breakdown updates in real-time to reflect the total cost. Agents can view the price breakdown at both the order level and individual passenger level, ensuring complete pricing transparency before proceeding to order creation.",
    },
    {
        "module": "Create Order",
        "name": "Order Creation without Payment",
        "feature_key": "F1.8 - SC_F2_8//Only order creation without payment (No Paym",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Seamless order creation workflow enabling agents to complete bookings without immediate payment",
            "Proactive payment reminders helping agents notify customers before payment expiry",
            "Greater payment success by allowing agents to extend payment time without losing the order",
            "Flexible offer revision support so agents can adjust offers and pricing before payment, based on customer changes",
            "Full pricing transparency with clear visibility of total fare, fare breakdown, and applied discounts, reducing disputes",
            "Real-time payment tracking allowing agents to see whether payment is completed, pending, or failed",
            "Clear order status visibility at both order and item level (flight, seats, baggage, meals) for effective servicing",
        ],
        "description": "This functionality enables end-to-end order creation and order visibility for an in-progress order. The system allows agents to create an order with all selected flights, passengers, and ancillaries without requiring immediate payment. Upon successful order creation, agents can view the order confirmation with PNR/Record Locator, order details, fare breakdown, and payment status. The order status is displayed at both the order level and individual item level (flights, seats, baggage, meals). Payment can be processed subsequently through ARD Web integration.",
    },
    {
        "module": "Create Order",
        "name": "Search Ancillaries",
        "feature_key": "F1.4-SC_F2_4//Search_ancillaries",
        "activation": "This feature will be activated by default by TCS.",
        "config_items": [
            "SSR code definitions and categories",
            "PTC eligibility rules per SSR",
            "Service grouping mechanism (configurable categories)",
            "Ancillary pricing and availability rules",
        ],
        "config_description": "The system provides an airline-configurable ancillary and SSR management framework accessible only to authorized users:",
        "benefits": [
            "Faster and flexible SSR management by allowing easy configuration and updates across categories without code changes",
            "Improved compliance and accuracy by ensuring agents offer only PTC-eligible services (Adult, Child, Infant)",
            "Better agent efficiency and usability by displaying only relevant ancillary services for each customer booking",
            "Simplified service management by enabling easy visibility and handling of related services together",
        ],
        "description": "The system supports ancillaries offered at the appropriate level (e.g., bound/segment-level or flight-level) based on configuration and allows agents to retrieve all applicable ancillaries using the service catalogue. Ancillaries are grouped by airline-configured categories (e.g., Baggage, Meals, Lounge, Priority Services). The system filters services based on PTC eligibility, ensuring only applicable services are displayed for each passenger type.",
    },
    {
        "module": "Create Order",
        "name": "Display & Select Ancillary",
        "feature_key": "F1.5-SC_F2_5//Display_&_Select_Ancillary",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Clear visibility of included services vs add-ons, helping agents quickly explain what is part of the offer",
            "Accurate pricing communication for all selected services, reducing confusion and disputes",
            "Precise baggage selection by clearly presenting the most suitable options per passenger",
            "Personalized service offerings tailored to individual passenger preferences and needs",
            "Ability to upsell relevant add-on services before checkout in a controlled manner",
            "Full review of selected ancillaries before order confirmation",
            "Transparent total cost visibility of ancillaries prior to payment",
            "Easy order updates to reflect last-minute passenger preference changes without recreating the booking",
        ],
        "description": "The system displays all applicable ancillaries/services for the selected offer/flight retrieved from the service catalogue, grouped by airline-configured categories (e.g., Baggage, Meals, Lounge). Agents can select ancillaries per passenger, specify quantities where applicable, and view pricing for each service. Selected ancillaries are added to the cart with full price breakdown visibility. Agents can modify or remove ancillaries from the cart before proceeding to order confirmation. The system supports both free (included) and paid ancillary services.",
    },
    {
        "module": "Create Order",
        "name": "Ancillary Seatmap",
        "feature_key": "F1.6-SC_F2_6//Ancillary__Seatmap_(Display,_Select,_View_Pric",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Visual seat selection interface displaying real-time seat maps per flight segment",
            "Clear differentiation between seat types (standard, extra legroom, premium) with pricing",
            "Multi-segment seat assignment allowing agents to select seats across all flight segments",
            "Per-passenger seat visibility enabling seat assignments for all passengers on the booking",
            "Optional seat selection allowing agents to proceed without seat selection if preferred",
            "Cart integration showing assigned seats alongside other ancillaries with total pricing",
            "Seat modification capability enabling agents to change or remove seats before order confirmation",
        ],
        "description": "This functionality enables agents to view and select seats as an optional ancillary during booking by retrieving and displaying real-time seat maps per flight segment, applying eligibility rules, and showing seat types with pricing. Seat selection is exposed under the Services category and allows agents to assign seats per passenger per segment, with all passengers visible and selectable on the seat map and the ability to switch between segments. The system shows seat availability, type (standard, extra legroom, premium), and pricing. Agents can proceed without seat selection if the customer chooses not to select seats.",
    },
    {
        "module": "Create Order",
        "name": "Integrate with CRM Platform",
        "feature_key": "F1.19-SC_F2_4-Integrate_with_CRM_Platfom.",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Uninterrupted agent productivity by eliminating the need for repeated logins through seamless SSO access",
            "Faster and seamless access to SCUI directly from CRM without manual navigation or re-authentication",
            "Reduced manual data entry by auto-populating customer information from CRM, improving speed and accuracy",
            "Quicker and more accurate booking creation using prefilled customer details",
            "Graceful handling of missing or partial customer data from CRM with clear indicators and manual entry options",
        ],
        "description": "This functionality enables seamless CRM and SCUI integration using SSO and secure data exchange. When an authenticated agent launches SCUI from CRM (in a new tab or embedded view as configured), SCUI validates the agent's authentication using SSO without requiring additional login. Customer details (First Name, Last Name, Email, Phone, Frequent Flyer Number) are automatically retrieved from CRM and populated in the booking creation form. If customer details are missing or incomplete, the system displays clear indicators and allows manual entry. Agents can review and edit pre-populated data before proceeding with booking creation.",
    },
    {
        "module": "Create Order",
        "name": "Integrate with ARD Web",
        "feature_key": "F1.98-SC_F2_New_ARD_SCUI",
        "activation": "This feature will be activated by default by TCS.",
        "benefits": [
            "Uninterrupted workflow by eliminating multiple logins through seamless SSO access",
            "Smooth task continuity with direct navigation between SCUI and ARDWeb without manual steps",
            "Auto-loaded booking context in ARDWeb, saving time by avoiding manual PNR search",
            "Clear operational guidance when features are unavailable, enabling agents to proceed via alternative processes",
            "Seamless payment processing through direct redirection to ARDWeb",
            "Global navigation link accessible from all SCUI screens for quick ARDWeb access",
        ],
        "description": "This functionality enables seamless navigation and deep linking between SCUI and ARDWeb using SSO, without requiring agents to re-enter credentials. Agents can launch ARDWeb directly from SCUI — via a global navigation link accessible from all screens, from the order confirmation page for payment processing, or with PNR context for automatic booking retrieval. When features are unavailable in SCUI, clear instructions guide agents to proceed via ARDWeb or alternative processes. The system supports deep linking with PNR context so that the corresponding booking details automatically open in ARDWeb without manual search.",
    },
]

# Map for matching user stories to features
FEATURE_KEY_MAP = {
    "F1.1 - SC_F2_1": "F1.1 - SC_F2_1//Search Criteria_Offer Search",
    "F1.2 - SC_F2_2": "F1.2 - SC_F2_2//Display_offers",
    "Search": "F1.1 - SC_F2_1//Search Criteria_Offer Search",
    "Display_offers": "F1.2 - SC_F2_2//Display_offers",
}


# ─────────────────────────────────────────────────────────────
# Build the document
# ─────────────────────────────────────────────────────────────

def build_release_notes():
    """Main entry point — builds the complete release notes DOCX."""

    print("[1/10] Reading user stories from Excel...")
    stories = read_user_stories(EXCEL_PATH)
    overview = read_overview(EXCEL_PATH)
    print(f"        Found {sum(len(v) for v in stories.values())} user stories across {len(stories)} features")
    print(f"        Found {len(overview)} features in overview")

    print("[2/10] Reading PTR list from Excel...")
    ptr_data = read_ptr_list(PTR_EXCEL_PATH)
    print(f"        Additional Changes (New changes=Yes): {len(ptr_data['additional_changes'])}")
    print(f"        Active PTRs: {len(ptr_data['active_ptrs'])}")
    print(f"        Moved to Next Release: {len(ptr_data['moved_to_next_release'])}")
    print(f"        Backlog: {len(ptr_data['backlog'])}")

    print("[3/10] Creating document from template...")
    # Use the template to preserve styles, then clear content paragraphs/tables
    doc = Document(TEMPLATE_DOCX)

    # Collect elements to remove (preserve sectPr which holds page layout)
    elements_to_remove = []
    for element in doc.element.body:
        if element.tag != qn('w:sectPr'):
            elements_to_remove.append(element)
    for element in elements_to_remove:
        doc.element.body.remove(element)

    print("[4/10] Building cover page...")
    build_cover_page(doc)

    print("[5/10] Building 'How to read this document' section...")
    build_how_to_read(doc)

    print("[6/10] Building 'What's new' summary section...")
    build_whats_new_summary(doc)

    print("[7/10] Building 'New developments' detailed sections...")
    build_new_developments(doc, stories)

    print("[8/10] Building PTR sections (Additional Changes, Active PTRs, Moved to Next Release, Backlog)...")
    build_ptr_sections(doc, ptr_data)

    print("[9/10] Building 'Product fixes' and 'Where to get more info' sections...")
    build_product_fixes(doc)
    build_where_to_get_info(doc)

    print("[10/10] Saving document...")
    doc.save(OUTPUT_PATH)
    print(f"\n[DONE] Release Notes saved to: {OUTPUT_PATH}")
    print(f"       File size: {os.path.getsize(OUTPUT_PATH):,} bytes")


# ─────────────────────────────────────────────────────────────
# Section builders
# ─────────────────────────────────────────────────────────────

def build_cover_page(doc: Document):
    """Build the cover/title page with logo and branding."""

    # Add TCS logo
    logo_path = os.path.join(IMAGES_DIR, "img_b0_0_rId12.png")
    if os.path.exists(logo_path):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run = p.add_run()
        run.add_picture(logo_path, width=Inches(2.0))

    # Add cover background image
    cover_img = os.path.join(IMAGES_DIR, "img_b0_1_rId14.jpg")
    if os.path.exists(cover_img):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run()
        run.add_picture(cover_img, width=Inches(6.5))

    # Title block
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run("TCS AgentAssist")
    run.bold = True
    run.font.size = Pt(28)
    run.font.color.rgb = TCS_DARK_BLUE
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run("Service Center UI (SCUI)")
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = TCS_DARK_BLUE
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run("Release Notes v2.0")
    run.bold = True
    run.font.size = Pt(20)
    run.font.color.rgb = TCS_PURPLE
    run.font.name = "Calibri"

    # Date and version info
    p = doc.add_paragraph()
    run = p.add_run(f"Publication Date: {datetime.now().strftime('%B %d, %Y')}")
    run.font.size = Pt(12)
    run.font.color.rgb = TCS_DARK_BLUE
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    run = p.add_run("Increment 1 & Increment 2 — Consolidated Release")
    run.font.size = Pt(12)
    run.font.color.rgb = TCS_DARK_BLUE
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    run = p.add_run("Confidential — For Airline Customer Use Only")
    run.italic = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)
    run.font.name = "Calibri"

    doc.add_page_break()


def build_how_to_read(doc: Document):
    """Build the 'How to read this document' section."""

    doc.add_heading("How to read this document", level=1)

    # Purpose
    doc.add_heading("Purpose", level=2)
    doc.add_paragraph(
        "The purpose of the Release Note is to announce and describe the latest new enhancements "
        "of TCS AgentAssist Service Center UI (SCUI). It also aims to highlight the new enhancements "
        "and features delivered in this release for the airline industry Offer & Order management platform."
    )
    doc.add_paragraph(
        "This release (v2.0) covers all features delivered across Increment 1 and Increment 2, "
        "encompassing the complete Create Order workflow including flight search, offer display, "
        "passenger management, ancillary services, seat selection, fare breakdown, order creation, "
        "CRM integration, and ARD Web integration."
    )

    # Terminology
    doc.add_heading("Terminology", level=2)

    # Feature types
    p = doc.add_paragraph()
    run = p.add_run("Feature types")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    doc.add_paragraph(
        "Mandatory features will be activated to ensure product performance as per design.",
        style="List Bullet"
    )
    doc.add_paragraph(
        "Optional features may be activated or not depending on airline preferences. Some optional "
        "features are activated by default and enable a configuration update to deactivate them.",
        style="List Bullet"
    )

    # Feature qualifications
    p = doc.add_paragraph()
    run = p.add_run("Feature qualifications")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    doc.add_paragraph(
        "Baseline features are included in the product for all customers at no additional charge.",
        style="List Bullet"
    )
    doc.add_paragraph(
        "Premium features are optional and charged in addition to the baseline contract.",
        style="List Bullet"
    )
    doc.add_paragraph(
        "For Baseline or Premium features, there may be implementation fees that will be indicated "
        "with \"Chargeable configuration update required\"."
    )

    # Activation types
    p = doc.add_paragraph()
    run = p.add_run("Activation types")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    doc.add_paragraph("New features are subjected to the following types of activation:")

    doc.add_paragraph("Activated by default: no airline action required", style="List Bullet")
    doc.add_paragraph("Configuration update required: airline action required", style="List Bullet")
    doc.add_paragraph("Chargeable configuration update required: airline action required", style="List Bullet")

    # Configuration types
    p = doc.add_paragraph()
    run = p.add_run("Configuration types")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    doc.add_paragraph("For cases when an activation requires a configuration update, there are two types:")

    doc.add_paragraph(
        "Airline self-service: configuration update to be done directly by the airline",
        style="List Bullet"
    )
    doc.add_paragraph(
        "TCS support: configuration update to be done by TCS upon airline request.",
        style="List Bullet"
    )

    doc.add_paragraph(
        "For cases when the configuration type is Airline self-service, the following updates "
        "should be done by the airline:"
    )
    doc.add_paragraph("Admin Console setup: Application, Role, Permission, and Data type", style="List Bullet")
    doc.add_paragraph("Business Rules: Create or update rules as required.", style="List Bullet")

    doc.add_paragraph(
        "For cases when support from TCS is required, the airline should submit a request using "
        "one of the following methods as indicated:"
    )
    doc.add_paragraph("Service Request: Create a Service Request via the support portal.", style="List Bullet")
    doc.add_paragraph("Change Proposal: Submit a Change Proposal through the designated channel.", style="List Bullet")
    doc.add_paragraph("Configuration Request: Request a configuration change through the admin portal.", style="List Bullet")

    doc.add_page_break()


def build_whats_new_summary(doc: Document):
    """Build the 'What's new' summary section with the feature table."""

    doc.add_heading("What's new", level=1)

    doc.add_heading("New developments", level=2)

    doc.add_paragraph(
        "The following table summarizes all features included in this release across "
        "Increment 1 and Increment 2:"
    )

    # Build the summary table
    table = doc.add_table(rows=1, cols=5)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    try:
        table.style = "Table Grid"
    except KeyError:
        pass

    # Header row
    headers = ["Module", "Features", "Type", "Airline Action?", "Qualification"]
    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        set_cell_text(cell, header, bold=True, font_size=9, color=WHITE)
        set_cell_shading(cell, TABLE_HEADER_BG)

    # Feature rows
    feature_rows = [
        ("Create Order", "Search Criteria/Offer Search", "Mandatory", "No", "Baseline"),
        ("Create Order", "Display list of Offers & Content", "Mandatory", "No", "Baseline"),
        ("Create Order", "Terms & Conditions/Fare Rules", "Mandatory", "No", "Baseline"),
        ("Create Order", "Select Offer", "Mandatory", "No", "Baseline"),
        ("Create Order", "Passenger Information Details", "Mandatory", "No", "Baseline"),
        ("Create Order", "Fare Breakdown", "Mandatory", "No", "Baseline"),
        ("Create Order", "Order Creation without Payment", "Mandatory", "No", "Baseline"),
        ("Create Order", "Search Ancillaries", "Mandatory", "Configuration update required", "Baseline"),
        ("Create Order", "Display & Select Ancillary", "Mandatory", "No", "Baseline"),
        ("Create Order", "Ancillary Seatmap", "Mandatory", "No", "Baseline"),
        ("Create Order", "Baggage Policy Details", "Mandatory", "No", "Baseline"),
        ("Create Order", "Integrate with CRM Platform", "Mandatory", "Configuration update required", "Baseline"),
        ("Create Order", "Integrate with ARD Web", "Mandatory", "Configuration update required", "Baseline"),
    ]

    for row_idx, (module, feature, ftype, action, qual) in enumerate(feature_rows):
        row = table.add_row()
        values = [module, feature, ftype, action, qual]
        for i, val in enumerate(values):
            set_cell_text(row.cells[i], val, font_size=9)
            if row_idx % 2 == 0:
                set_cell_shading(row.cells[i], TABLE_ALT_BG)

    # Set column widths
    for row in table.rows:
        row.cells[0].width = Inches(1.2)
        row.cells[1].width = Inches(2.5)
        row.cells[2].width = Inches(1.0)
        row.cells[3].width = Inches(1.5)
        row.cells[4].width = Inches(1.0)

    doc.add_paragraph()

    # Product fixes summary
    doc.add_heading("Product fixes", level=2)
    doc.add_paragraph("This section is not applicable for this delivery.")

    doc.add_page_break()


def build_new_developments(doc: Document, stories: Dict[str, List[Dict[str, str]]]):
    """Build the detailed 'New developments' section for each feature."""

    doc.add_heading("New developments", level=1)

    doc.add_heading("Create Order", level=2)

    for feat_idx, feature in enumerate(FEATURE_SECTIONS):
        # Feature heading (H3)
        doc.add_heading(feature["name"], level=3)

        # ── Activation details ──
        doc.add_heading("Activation details", level=4)
        doc.add_paragraph(feature["activation"])

        # Activation detail table
        act_table = doc.add_table(rows=2, cols=4)
        try:
            act_table.style = "Table Grid"
        except KeyError:
            pass

        # Header row
        act_headers = ["Type", "Qualification", "", ""]
        for i, h in enumerate(act_headers):
            set_cell_text(act_table.rows[0].cells[i], h if h else "", bold=True, font_size=9, color=WHITE)
            set_cell_shading(act_table.rows[0].cells[i], TABLE_HEADER_BG)

        # Data row
        act_data = ["Activation type", "Activated by default", "Mandatory", "Baseline"]
        for i, d in enumerate(act_data):
            set_cell_text(act_table.rows[1].cells[i], d, font_size=9)

        doc.add_paragraph()

        # ── Configuration/Customization Options ──
        if "config_items" in feature:
            doc.add_heading("Configuration/Customization Options", level=4)
            doc.add_paragraph(feature.get("config_description", "The following can be configured:"))
            for item in feature["config_items"]:
                doc.add_paragraph(item, style="List Paragraph")

        # ── Main benefits ──
        doc.add_heading("Main benefits", level=4)
        for benefit in feature["benefits"]:
            doc.add_paragraph(benefit, style="List Paragraph")

        # ── Functional description ──
        doc.add_heading("Functional description", level=4)
        doc.add_paragraph(feature["description"])

        # ── Screenshot if available ──
        if "image" in feature:
            img_path = os.path.join(IMAGES_DIR, feature["image"])
            if os.path.exists(img_path):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run()
                run.add_picture(img_path, width=Inches(5.5))

                # Caption
                cap = doc.add_paragraph()
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap_run = cap.add_run(feature.get("image_caption", ""))
                cap_run.italic = True
                cap_run.font.size = Pt(9)
                cap_run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
                cap_run.font.name = "Calibri"

        # ── User Stories Delivered ──
        matched_stories = find_matching_stories(feature, stories)
        if matched_stories:
            doc.add_heading("User Stories Delivered", level=4)
            doc.add_paragraph(
                f"The following {len(matched_stories)} user stories were delivered for this feature:"
            )

            # User stories table
            us_table = doc.add_table(rows=1, cols=4)
            try:
                us_table.style = "Table Grid"
            except KeyError:
                pass

            us_headers = ["Story ID", "Increment", "Title", "Business Value"]
            for i, h in enumerate(us_headers):
                set_cell_text(us_table.rows[0].cells[i], h, bold=True, font_size=8, color=WHITE)
                set_cell_shading(us_table.rows[0].cells[i], TABLE_HEADER_BG)

            for s_idx, story in enumerate(matched_stories):
                row = us_table.add_row()
                set_cell_text(row.cells[0], story["id"], font_size=8)
                set_cell_text(row.cells[1], story["increment"], font_size=8)
                set_cell_text(row.cells[2], story["title"], font_size=8)
                biz_val = story["business_value"]
                if len(biz_val) > 120:
                    biz_val = biz_val[:120] + "..."
                set_cell_text(row.cells[3], biz_val, font_size=8)
                if s_idx % 2 == 0:
                    for cell in row.cells:
                        set_cell_shading(cell, TABLE_ALT_BG)

            # Set column widths
            for row in us_table.rows:
                row.cells[0].width = Inches(1.0)
                row.cells[1].width = Inches(1.0)
                row.cells[2].width = Inches(2.5)
                row.cells[3].width = Inches(2.5)

        doc.add_paragraph()

        # Page break between major features (not after the last one)
        if feat_idx < len(FEATURE_SECTIONS) - 1:
            doc.add_page_break()


def find_matching_stories(feature: Dict, stories: Dict[str, List[Dict[str, str]]]) -> List[Dict[str, str]]:
    """Find user stories matching a feature using partial key matching."""
    feature_key = feature.get("feature_key", "")
    matched = []

    for story_feature_key, story_list in stories.items():
        # Direct match
        if feature_key and feature_key == story_feature_key:
            matched.extend(story_list)
            continue

        # Partial match — check if the feature key is contained in the story feature key
        if feature_key and feature_key[:20] in story_feature_key:
            matched.extend(story_list)
            continue

        # Check if the story feature key contains the feature name
        feature_name = feature.get("name", "")
        if feature_name and feature_name.lower().replace(" ", "_") in story_feature_key.lower().replace(" ", "_"):
            matched.extend(story_list)
            continue

    # Deduplicate by story ID
    seen = set()
    unique = []
    for s in matched:
        if s["id"] not in seen:
            seen.add(s["id"])
            unique.append(s)

    return unique


def _clean_ptr_title(raw_title: str) -> str:
    """Strip the common PTR prefix noise to get a clean, readable title.
    
    Example input:  'Nevio:AY:PDT:AY:FRP:NSCUI:BPT: Multicity journey option...'
    Example output: 'Multicity journey option...'
    
    Also handles 'PTR 38725664 :Nevio:AY:...' prefix pattern.
    """
    import re
    # Remove leading 'PTR <number> :' if present
    title = re.sub(r'^PTR\s*\d+\s*:\s*', '', raw_title)
    # Remove the 'Nevio:AY:PDT:AY:FRP:NSCUI:BPT:' or 'AY:FRP:NSCUI:BPT:' prefix chain
    title = re.sub(r'^(?:Nevio:)?(?:AY:)?(?:PDT:)?(?:AY:)?(?:FRP:)?(?:NSCUI:)?(?:BPT:)?\s*', '', title)
    return title.strip()


def build_ptr_sections(doc: Document, ptr_data: Dict[str, List[Dict[str, str]]]):
    """Build the 4 PTR-based sections:
    1. Additional Changes   (Source: PTR list | Filter: New changes = Yes | Format: title bullets)
    2. Active PTRs          (Source: PTR list | Filter: Status in [Dev In-progress, Fixed-Ready To retest, New, Pending-Amadeus] | Format: PTR# + title table)
    3. Moved to Next Release(Source: PTR list | Filter: Status = Moved to BA2 | Format: PTR# + title table)
    4. Backlog              (Source: PTR list | Filter: Status = Backlog | Format: PTR# + title table)
    """

    # ────────────────────────────────────────────────────
    # 1. Additional Changes
    # ────────────────────────────────────────────────────
    doc.add_page_break()
    doc.add_heading("Additional Changes", level=1)

    # Source/filter metadata
    p = doc.add_paragraph()
    run = p.add_run("Source: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("PTR List")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("  |  Filter: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("New changes = Yes")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph(
        "The following items represent additional changes and enhancements "
        "identified during testing and delivered as part of this release:"
    )

    additional = ptr_data.get("additional_changes", [])
    if additional:
        for item in additional:
            clean_title = _clean_ptr_title(item["title"])
            doc.add_paragraph(clean_title, style="List Bullet")
    else:
        doc.add_paragraph("No additional changes in this release.")

    doc.add_paragraph()

    # ────────────────────────────────────────────────────
    # 2. Active PTRs
    # ────────────────────────────────────────────────────
    doc.add_page_break()
    doc.add_heading("Active PTRs", level=1)

    p = doc.add_paragraph()
    run = p.add_run("Source: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("PTR List")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("  |  Filter: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("Status = Dev In-progress, Fixed - Ready to Retest, New, Pending-Amadeus")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph(
        "The following PTRs are currently active and being addressed. "
        "These items are in various stages of resolution including development, "
        "testing, and vendor dependency:"
    )

    active = ptr_data.get("active_ptrs", [])
    if active:
        _build_ptr_table(doc, active, show_status=True)
    else:
        doc.add_paragraph("No active PTRs at this time.")

    doc.add_paragraph()

    # ────────────────────────────────────────────────────
    # 3. Moved to Next Release
    # ────────────────────────────────────────────────────
    doc.add_page_break()
    doc.add_heading("Moved to Next Release", level=1)

    p = doc.add_paragraph()
    run = p.add_run("Source: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("PTR List")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("  |  Filter: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("Status = Moved to Next Release")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph(
        "The following PTRs have been evaluated and moved to the next release cycle. "
        "These items will be addressed in the upcoming increment:"
    )

    moved = ptr_data.get("moved_to_next_release", [])
    if moved:
        _build_ptr_table(doc, moved, show_status=False)
    else:
        doc.add_paragraph("No items moved to next release.")

    doc.add_paragraph()

    # ────────────────────────────────────────────────────
    # 4. Backlog
    # ────────────────────────────────────────────────────
    doc.add_page_break()
    doc.add_heading("Backlog", level=1)

    p = doc.add_paragraph()
    run = p.add_run("Source: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("PTR List")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("  |  Filter: ")
    run.bold = True
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
    run = p.add_run("Status = Backlog")
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    doc.add_paragraph(
        "The following PTRs are in the backlog and will be prioritized "
        "in future release planning:"
    )

    backlog = ptr_data.get("backlog", [])
    if backlog:
        _build_ptr_table(doc, backlog, show_status=False)
    else:
        doc.add_paragraph("No items in backlog.")

    doc.add_paragraph()


def _build_ptr_table(doc: Document, items: List[Dict[str, str]], show_status: bool = False):
    """Build a formatted PTR table with PTR#, Title, and optionally Status columns."""

    if show_status:
        col_count = 3
        headers = ["PTR #", "Title", "Status"]
    else:
        col_count = 2
        headers = ["PTR #", "Title"]

    table = doc.add_table(rows=1, cols=col_count)
    try:
        table.style = "Table Grid"
    except KeyError:
        pass

    # Header row
    for i, h in enumerate(headers):
        set_cell_text(table.rows[0].cells[i], h, bold=True, font_size=9, color=WHITE)
        set_cell_shading(table.rows[0].cells[i], TABLE_HEADER_BG)

    # Data rows
    for idx, item in enumerate(items):
        row = table.add_row()
        set_cell_text(row.cells[0], item["ptr"], font_size=9)
        clean_title = _clean_ptr_title(item["title"])
        set_cell_text(row.cells[1], clean_title, font_size=9)
        if show_status:
            set_cell_text(row.cells[2], item["status"], font_size=9)

        if idx % 2 == 0:
            for cell in row.cells:
                set_cell_shading(cell, TABLE_ALT_BG)

    # Set column widths
    for row in table.rows:
        if show_status:
            row.cells[0].width = Inches(1.2)
            row.cells[1].width = Inches(4.3)
            row.cells[2].width = Inches(1.5)
        else:
            row.cells[0].width = Inches(1.2)
            row.cells[1].width = Inches(5.8)


def build_product_fixes(doc: Document):
    """Build the 'Product fixes' section."""
    doc.add_page_break()
    doc.add_heading("Product fixes", level=1)
    doc.add_paragraph("Not applicable — This is the debut consolidated release covering Increment 1 & Increment 2.")


def build_where_to_get_info(doc: Document):
    """Build the 'Where to get more info' section."""
    doc.add_page_break()
    doc.add_heading("Where to get more info", level=1)

    # Release Notes
    doc.add_heading("Release Notes", level=2)

    p = doc.add_paragraph()
    run = p.add_run("Last published: ")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"
    run = p.add_run(datetime.now().strftime("%B %Y"))
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    p = doc.add_paragraph()
    run = p.add_run("Upcoming:")
    run.bold = True
    run.font.size = Pt(11)
    run.font.name = "Calibri"

    doc.add_paragraph(
        "TCS AgentAssist has tentatively scheduled the following dates for upcoming Release Notes."
    )
    doc.add_paragraph(
        "Note: dates for upcoming publications are tentative and subject to change."
    )

    # Upcoming releases table
    schedule_table = doc.add_table(rows=5, cols=4)
    try:
        schedule_table.style = "Table Grid"
    except KeyError:
        pass

    schedule_headers = ["Planning Increment", "Duration", "Publication Date", "Walkthrough Date"]
    for i, h in enumerate(schedule_headers):
        set_cell_text(schedule_table.rows[0].cells[i], h, bold=True, font_size=9, color=WHITE)
        set_cell_shading(schedule_table.rows[0].cells[i], TABLE_HEADER_BG)

    schedule_data = [
        ("#26.1 (1Q)", "January - March 2026", "March 2026", "April 2026"),
        ("#26.2 (2Q)", "April - June 2026", "June 2026", "July 2026"),
        ("#26.3 (3Q)", "July - September 2026", "September 2026", "October 2026"),
        ("#26.4 (4Q)", "October - December 2026", "December 2026", "January 2027"),
    ]

    for r_idx, row_data in enumerate(schedule_data):
        for c_idx, val in enumerate(row_data):
            set_cell_text(schedule_table.rows[r_idx + 1].cells[c_idx], val, font_size=9)
            if r_idx % 2 == 0:
                set_cell_shading(schedule_table.rows[r_idx + 1].cells[c_idx], TABLE_ALT_BG)

    doc.add_paragraph()

    # User Guides
    doc.add_heading("User Guides", level=2)

    p = doc.add_paragraph()
    run = p.add_run(
        "The AgentAssist User Guide provides a comprehensive set of descriptions for all available "
        "modules and capabilities, plus how to activate, configure, customize, and use them."
    )
    run.bold = True
    run.font.size = Pt(10)
    run.font.name = "Calibri"

    doc.add_paragraph("User Manual")
    doc.add_paragraph("Be sure to review the What's New section to see what's changed from the previous edition.")

    # Document Revision History
    doc.add_heading("Document Revision History", level=2)

    rev_table = doc.add_table(rows=3, cols=4)
    try:
        rev_table.style = "Table Grid"
    except KeyError:
        pass

    rev_headers = ["Version", "Date", "Author", "Description"]
    for i, h in enumerate(rev_headers):
        set_cell_text(rev_table.rows[0].cells[i], h, bold=True, font_size=9, color=WHITE)
        set_cell_shading(rev_table.rows[0].cells[i], TABLE_HEADER_BG)

    rev_data = [
        ("1.0", "2025", "TCS AgentAssist Team", "Initial release — Increment 1 features"),
        ("2.0", datetime.now().strftime("%B %Y"), "TCS AgentAssist Team",
         "Consolidated release — Increment 1 & 2 features including ancillaries, seatmap, CRM & ARD integration"),
    ]

    for r_idx, row_data in enumerate(rev_data):
        for c_idx, val in enumerate(row_data):
            set_cell_text(rev_table.rows[r_idx + 1].cells[c_idx], val, font_size=9)
            if r_idx % 2 == 0:
                set_cell_shading(rev_table.rows[r_idx + 1].cells[c_idx], TABLE_ALT_BG)


# ─────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 60)
    print("  SCUI Release Notes v2.0 Generator")
    print("  TCS AgentAssist - Airline Offer & Order Platform")
    print("=" * 60)
    print()
    build_release_notes()
