// Visa2AU mic worklet.
//
// ScriptProcessorNode is deprecated and its `onaudioprocess` does NOT fire on
// iOS/WebKit when fed by createMediaStreamSource (a documented WebKit bug), and
// in Chrome it misses callbacks from some external microphones. It can also be
// garbage-collected mid-call, which stops capture without any error.
//
// An AudioWorkletProcessor gets every 128-frame render quantum on the audio
// thread. Chunks are batched to ~4096 samples and posted to the page, where the
// adapter downsamples to 16 kHz and sends 20 ms audio_chunk frames.
class V2auMic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(4096);
    this.n = 0;
  }
  process(inputs) {
    var ch = inputs[0] && inputs[0][0];
    if (!ch || !ch.length) return true;
    if (this.n + ch.length > this.buf.length) {
      this.port.postMessage(this.buf.slice(0, this.n));
      this.n = 0;
    }
    this.buf.set(ch, this.n);
    this.n += ch.length;
    return true;
  }
}
registerProcessor('v2au-mic', V2auMic);
