// TTS Translator (Feature 2) API client.
import { api } from './api';

export interface TtsProcessResult {
  source_text: string;
  translated_text: string;
  source_language: string;
  source_language_code: string;
  target_language: string;
}

// Send a recorded/uploaded audio clip. Returns transcript + translation (FREE).
export async function processClip(
  blob: Blob,
  targetLanguageName: string,
  filename = 'clip.webm',
): Promise<TtsProcessResult> {
  const form = new FormData();
  form.append('file', blob, filename);
  form.append('target_language', targetLanguageName);
  const res = await api.post<TtsProcessResult>('/api/tts-translator/process', form);
  return res.data;
}

// Translate already-transcribed text (from the live WS) to the target language.
// FREE — only the Speak press is billed.
export async function translateText(text: string, targetLanguageName: string): Promise<string> {
  const res = await api.post<{ translated_text: string }>(
    '/api/tts-translator/translate-text',
    { text, target_language: targetLanguageName },
  );
  return res.data.translated_text;
}

// Synthesize the (English) translation. Charges TTS_PRESS_CREDIT_COST.
// Returns a WAV object URL the caller can play + must revoke later.
export async function speak(text: string, voice?: string): Promise<string> {
  const res = await api.post('/api/tts-translator/speak', { text, voice }, {
    responseType: 'blob',
  });
  // Force the MIME to audio/wav. Android Chrome rejects an object URL whose blob
  // has an empty/wrong type with "audio source not found" — re-wrap to be safe.
  const raw = res.data as Blob;
  const blob = new Blob([raw], { type: 'audio/wav' });
  return URL.createObjectURL(blob);
}
