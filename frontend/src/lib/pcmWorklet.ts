// Shared PCM16 capture AudioWorklet source.
//
// Downsamples the device's native mic rate to 16kHz mono PCM16 and posts each
// chunk as an Int16Array buffer (transferred). Used by the live-streaming
// speech features (Voice/Chat AI Assistant, TTS Translator live transcribe) to send raw PCM
// over a WebSocket. 16kHz mono s16le matches what Groq Whisper / AssemblyAI expect.
export const PCM_WORKLET_CODE = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.inputRate = opts.inputRate || sampleRate;
    this.targetRate = opts.targetRate || 16000;
    this.ratio = this.inputRate / this.targetRate;
    this.bufferSize = 4096;
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
    this.srcPos = 0;
  }
  process(inputs) {
    const input = inputs[0];
    if (input && input.length > 0) {
      const ch = input[0];
      if (this.ratio <= 1.0001) {
        for (let i = 0; i < ch.length; i++) {
          this.buffer[this.bytesWritten++] = ch[i];
          if (this.bytesWritten >= this.bufferSize) this._flush();
        }
      } else {
        while (this.srcPos < ch.length) {
          const idx = Math.floor(this.srcPos);
          const frac = this.srcPos - idx;
          const s0 = ch[idx];
          const s1 = idx + 1 < ch.length ? ch[idx + 1] : s0;
          this.buffer[this.bytesWritten++] = s0 + (s1 - s0) * frac;
          if (this.bytesWritten >= this.bufferSize) this._flush();
          this.srcPos += this.ratio;
        }
        this.srcPos -= ch.length;
      }
    }
    return true;
  }
  _flush() {
    const pcm16 = new Int16Array(this.bufferSize);
    for (let j = 0; j < this.bufferSize; j++) {
      const s = Math.max(-1, Math.min(1, this.buffer[j]));
      pcm16[j] = s < 0 ? s * 0x8000 : s * 0x7FFF;
    }
    this.port.postMessage(pcm16.buffer, [pcm16.buffer]);
    this.buffer = new Float32Array(this.bufferSize);
    this.bytesWritten = 0;
  }
}
registerProcessor('pcm-processor', PCMProcessor);
`;
