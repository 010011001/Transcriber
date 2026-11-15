# Conversational voice rollback reference

Source snapshot before the Chat Assistant migration, baseline 04907c6.
Contains only the seven listed assistant source/client files, never credentials
or environment files. Production uses text chat; shared speech providers remain
available to transcription and translation products.

The shared engine now lives in app/services/assistant_service.py; the former
voice_agent_service import is a compatibility alias. Legacy voice server paths
remain disabled by ASSISTANT_VOICE_ENABLED=false so old sessions can settle.
Rollback requires restoring the saved frontend, enabling that flag, and restoring
widget modes from the private deployment snapshot. Extract into a temporary
directory and review changes before restoring; do not overwrite newer work.
Legacy voice-client regression tests read this archive. Current widget behavior
is covered by frontend/tests/chat_library.spec.ts.
