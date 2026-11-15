-- Keep historical source types and webhooks readable; new typed chats have their own type.
ALTER TABLE public.transcriptions DROP CONSTRAINT IF EXISTS transcriptions_source_type_check;
ALTER TABLE public.transcriptions ADD CONSTRAINT transcriptions_source_type_check
 CHECK(source_type IN ('file','url','live','voice_ai','widget_chat','messenger','assistant_chat'));
ALTER TABLE public.widget_configs ALTER COLUMN mode SET DEFAULT 'chat';
UPDATE public.widget_configs SET mode='chat',voice_enabled=false WHERE mode<>'chat' OR voice_enabled;
NOTIFY pgrst,'reload schema';
