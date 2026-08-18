# Persona-based Document Generation Implementation

## Progress
- [x] Updated `GenerateRequest` in `server/main.py` to add `persona: Optional[str] = None`.
- [x] Updated `/api/generate` endpoint in `server/main.py` to pass `req.persona` to `generator.generate_document`.
- [x] Updated `generate_document` in `server/engine/generator.py` to accept `persona: str = None`.
- [x] Injected persona context into the `system_prompt` within `generate_document`.
- [x] Added `persona` state variable to `frontend/src/Generator.jsx`.
- [x] Added a text input field for Persona next to the style dropdown in `frontend/src/Generator.jsx`.
- [x] Updated the JSON body of the fetch request in `Generator.jsx` to include the `persona` value.
- [x] Replaced Persona text input with a dropdown select in `frontend/src/Generator.jsx`.
- [x] Updated `manual` style instruction in `server/engine/generator.py` to enforce the SCUI manual structure.

## Status
Completed! The backend is ready to accept a persona attribute and inject it into the GPT-4o system prompt, and the frontend allows the user to specify their target persona when generating a document.
