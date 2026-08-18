"""
Record a real session and build a user manual from it.

Run this, drive the application yourself in the browser window that opens,
then close the window. Every distinct screen you visit is captured, matched
to the right section of the reference manual, and written into a .docx.

    py -3 record_manual.py --persona "Business User"

Why manual driving: the booking flow only opens up once a search returns
real inventory, which an agent using invented test data can't reliably
produce. You walking it once guarantees the screens are real.
"""
import argparse
import asyncio
import os
import sys
import uuid

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()

from server.engine.bm25_search import BM25Search
from server.engine.context_builder import retrieve_business_context
from server.engine.docx_builder import build_docx_from_sections
from server.engine.docx_walker import walk_docx_sections
from server.engine.generator import Generator
from server.engine.retriever import Retriever
from server.engine.screen_matcher import match_screens_to_sections
from server.engine.session_recorder import record_session
from server.engine.ui_evidence import UIEvidenceStore
from server.engine.vector_store import VectorStore

APP_URL = "https://app-aai-uat-wapp-neu-01.azurewebsites.net/"
REFERENCE_DOC = os.path.join("docs", "SCUI_Manual_v2.0 (6).docx")
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=APP_URL)
    ap.add_argument("--doc", default=REFERENCE_DOC)
    ap.add_argument("--persona", default="Business User")
    ap.add_argument("--topic", default="SCUI Booking System")
    ap.add_argument("--out", default="")
    ap.add_argument("--name", default="QA Tester")
    ap.add_argument("--email", default="qa.tester@example.com")
    ap.add_argument("--office", default="TEST01")
    ap.add_argument("--no-login", action="store_true", help="don't auto-fill the sign-in form")
    args = ap.parse_args()

    if not os.path.exists(args.doc):
        print(f"Reference document not found: {args.doc}")
        return 1

    print(f"Reference document : {args.doc}")
    print(f"Application        : {args.url}")
    print(f"Persona            : {args.persona}\n")

    sections = walk_docx_sections(args.doc)
    print(f"Reference manual has {len(sections)} sections.")

    generator = Generator()
    run_id = f"recorded_{uuid.uuid4().hex[:8]}"
    evidence = UIEvidenceStore(DATA_DIR, run_id)
    evidence.start_run(args.url, args.persona, {"mode": "manual_recording"}, [])

    print("\n" + "=" * 68)
    print("  A browser window is opening.")
    print("  Walk through the application yourself — do a real search, pick a")
    print("  flight, go through passenger details, and so on.")
    print("  Each distinct screen is captured automatically.")
    print("  CLOSE THE BROWSER WINDOW when you're finished.")
    print("=" * 68 + "\n")

    def on_capture(entry):
        print(f"  captured [{entry['index']:02d}] {entry['label']}")

    login = None if args.no_login else {"name": args.name, "email": args.email, "office": args.office}
    screens = await record_session(args.url, evidence, login=login, on_capture=on_capture)
    evidence.finish_run("completed")

    print(f"\nCaptured {len(screens)} screens -> data/ui_evidence/{run_id}/")
    if not screens:
        print("No screens captured, nothing to build.")
        return 1

    print("\nSelecting sections for this persona…")
    kept = await generator.triage_sections_for_persona(sections, args.persona)
    print(f"  {len(kept)} of {len(sections)} sections kept.")

    print("Matching captured screens to sections…")
    mapping = await match_screens_to_sections(kept, screens, generator)
    print(f"  {len(mapping)} sections matched to a live screen "
          f"(the rest keep the reference document's own images).")
    for s_idx, scr_idx in sorted(mapping.items()):
        print(f"    {kept[s_idx]['heading'][:42]:44s} <- screen {scr_idx}: {screens[scr_idx]['label'][:32]}")

    # Business knowledge comes from the vector store, separately from the UI
    # evidence above -- see server/engine/context_builder.py.
    vector_store = VectorStore()
    bm25 = BM25Search()
    try:
        chunks = [p["payload"] for p in vector_store.scroll_all()]
        if chunks:
            bm25.add_documents(chunks)
    except Exception:
        pass
    retriever = Retriever(vector_store, bm25)
    base_filename = os.path.basename(args.doc)

    print("\nWriting sections…")
    adapted_sections, originals, gaps = [], [], []
    for i, section in enumerate(kept):
        screen = screens[mapping[i]] if i in mapping else None
        shot = screen["screenshot_path"] if screen else None
        print(f"  [{i + 1}/{len(kept)}] {section['heading'][:50]}{'  (live screenshot)' if shot else ''}")

        rag_context = retrieve_business_context(section, args.persona, retriever, exclude_source=base_filename)
        try:
            adapted = await generator.adapt_section_from_screenshot(
                section, shot, args.persona, args.topic, rag_context
            )
        except Exception as e:
            print(f"      (adaptation failed, using original text: {str(e)[:60]})")
            adapted = {
                "heading": section["heading"],
                "blocks": [b for b in section["blocks"] if b["type"] in ("paragraph", "subheading")],
            }
        for g in adapted.get("documentation_gaps", []) or []:
            gaps.append(f"{adapted.get('heading', section['heading'])}: {g}")

        if shot:
            originals.append({"level": section["level"], "blocks": [{"type": "image", "path": shot}]})
        else:
            originals.append({
                "level": section["level"],
                "blocks": [b for b in section["blocks"] if b["type"] == "image"],
            })
        adapted_sections.append(adapted)

    out_path = args.out or f"Manual_{args.persona.replace(' ', '_')}_{run_id}.docx"
    temp_path = build_docx_from_sections(
        f"Manual: {args.topic}", args.persona, adapted_sections, originals, gaps
    )
    os.replace(temp_path, out_path)

    print(f"\nDone.  {out_path}")
    print(f"  sections          : {len(adapted_sections)}")
    print(f"  live screenshots  : {len(mapping)}")
    print(f"  documentation gaps: {len(gaps)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
