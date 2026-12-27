// Microphone to 16 kHz PCM, and PCM of 24 kHz, or of the rate it is told, to the speakers, whatever rate the device runs at.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super(); this.step = sampleRate / 16000; this.out = new Int16Array(640); this.n = 0;
    // Leaves out what is too high for 16 kHz. Else it would come back as a wrong, lower sound, and change your voice.
    this.wide = this.step > 1 ? Math.ceil(10 * this.step) : 0; this.past = new Float32Array(2 * this.wide + 1024); this.held = 0; this.next = this.wide;
    this.fine = 32; this.weights = new Float32Array(this.wide * this.fine + 1);
    for (let i = 0; i < this.weights.length; i++) {
      const x = i / this.fine, a = Math.PI * x * 0.92 / this.step;
      this.weights[i] = (0.92 / this.step) * (a ? Math.sin(a) / a : 1) * (0.5 + 0.5 * Math.cos(Math.PI * x / this.wide));
    }
  }
  add(v) {
    this.out[this.n++] = Math.max(-1, Math.min(1, v)) * 32767;
    if (this.n === this.out.length) { this.port.postMessage(this.out.slice()); this.n = 0; }
  }
  process([input]) {
    const mono = input[0];
    if (!mono) return true;
    if (!this.wide) { for (const v of mono) this.add(v); return true; }
    this.past.set(mono, this.held); this.held += mono.length;
    for (; this.next + this.wide < this.held; this.next += this.step) {
      let sum = 0;
      for (let i = Math.ceil(this.next - this.wide); i <= this.next + this.wide; i++) sum += this.past[i] * this.weights[Math.round(Math.abs(this.next - i) * this.fine)];
      this.add(sum);
    }
    const drop = Math.floor(this.next - this.wide);
    if (drop > 512) { this.past.copyWithin(0, drop, this.held); this.held -= drop; this.next -= drop; }
    return true;
  }
}
class Speaker extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super(); this.queue = []; this.pos = 0; this.playing = false; this.held = 0; this.rate = 24000; this.most = processorOptions?.most ?? Infinity;
    this.port.onmessage = ({ data }) => {
      if (data === 'hush') { this.queue = []; this.pos = 0; this.held = 0; this.playing = false; }
      else if (typeof data === 'number') this.rate = data;
      else { this.queue.push(data); this.held += data.length; while (this.held > this.most) { this.held -= this.queue.shift().length - this.pos; this.pos = 0; } } // too far behind: skip
    };
  }
  process(_, [output]) {
    const out = output[0];
    // Hold back 60 ms at the start of a sentence, so network jitter doesn't chop it.
    if (!this.playing && (this.held >= 1440 || (this.held && this.waited++ > 40))) this.playing = true;
    if (!this.held) this.waited = 0;
    let peak = 0;
    for (let i = 0; this.playing && i < out.length; i++) {
      let chunk = this.queue[0];
      while (chunk && this.pos >= chunk.length) { this.pos -= chunk.length; this.held -= chunk.length; this.queue.shift(); chunk = this.queue[0]; }
      if (!chunk) { this.playing = false; this.pos = 0; this.held = 0; break; }
      const k = Math.floor(this.pos), a = chunk[k], b = k + 1 < chunk.length ? chunk[k + 1] : (this.queue[1]?.[0] ?? a);
      out[i] = (a + (b - a) * (this.pos - k)) / 32768;
      peak = Math.max(peak, Math.abs(out[i]));
      this.pos += this.rate / sampleRate;
    }
    for (let c = 1; c < output.length; c++) output[c].set(out);
    if (this.playing || this.was) this.port.postMessage(this.playing ? Math.max(peak, 0.001) : 0); // 0: it is over
    this.was = this.playing;
    return true;
  }
}
// Between the microphone and the browser's speech recognition, which stops now and then and takes a moment to start again.
// This keeps what you say meanwhile and hands it over afterwards. It catches up by leaving out silence.
// It also tells when a voice begins and ends in what it hands over.
class Patient extends AudioWorkletProcessor {
  constructor() {
    super();
    this.kept = []; this.past = []; this.hold = true; this.loud = 0; this.floor = 1; this.quiet = 0; this.voice = false;
    const blocks = (seconds) => Math.round(seconds * sampleRate / 128);
    this.edge = blocks(0.5); this.gap = blocks(0.15); this.most = blocks(20); this.memory = blocks(15);
    this.port.onmessage = ({ data: { hold, again = 0, sound, first } }) => {
      if (first) { // it was said before all that has come in from the microphone
        const later = this.kept; this.kept = [];
        for (let i = 0; i + 128 <= first.length; i += 128) this.take(Float32Array.from(first.subarray(i, i + 128), (v) => v / 32768));
        this.kept.push(...later);
        return;
      }
      if (sound) { // from the iPhone, already in the right rate
        for (let i = 0; i + 128 <= sound.length; i += 128) this.take(Float32Array.from(sound.subarray(i, i + 128), (v) => v / 32768));
        return;
      }
      this.hold = hold;
      if (hold && this.voice) this.port.postMessage(this.voice = false);
      if (again) this.kept.unshift(...this.past.splice(-blocks(again)));
      this.past = [];
    };
  }
  take(sound) {
    let sum = 0; for (const v of sound) sum += v * v;
    this.loud += (Math.sqrt(sum / sound.length) - this.loud) * 0.15;
    if (sum) this.floor = Math.min(this.floor * 1.001, this.loud + 1e-5); // the noise in the room: falls at once, rises slowly
    this.kept.push({ sound, voice: this.loud > this.floor * 3 + 0.002 });
    if (this.kept.length > this.most) this.kept.shift();
  }
  process([[sound]], [[out]]) {
    if (sound) this.take(sound.slice());
    if (this.hold) return true;
    // Behind, and in the middle of a silence: leave some of it out, but not so much that two requests become one.
    while (this.kept.length > 1 && this.quiet > this.edge && !this.kept.slice(0, this.edge).some((k) => k.voice)) this.kept.shift();
    const next = this.kept.shift();
    if (!next) return true;
    out.set(next.sound);
    this.past.push(next); if (this.past.length > this.memory) this.past.shift();
    this.quiet = next.voice ? 0 : this.quiet + 1;
    if (next.voice !== this.voice && (next.voice || this.quiet > this.gap)) this.port.postMessage(this.voice = next.voice);
    return true;
  }
}
registerProcessor('mic', Mic);
registerProcessor('patient', Patient);
registerProcessor('speaker', Speaker);
