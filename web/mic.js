// Use the playback clock, not wall time, for sample-accurate bar boundaries.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.port.onmessage = ({ data }) => {
      if (data.finish) this.done();
      else {
        this.start = data.frame;
        this.length = data.length;
        this.samples = new Float32Array(data.length);
        this.used = 0;
      }
    };
  }
  done() {
    if (!this.samples) return;
    const samples = this.samples.slice(0, this.used);
    this.samples = null;
    this.port.postMessage(samples, [samples.buffer]);
  }
  process(inputs) {
    const x = inputs[0]?.[0];
    if (!this.samples) return true;
    const t = currentFrame - this.start;
    if (x && t + x.length > 0 && t < this.length) {
      const begin = Math.max(0, -t),
        end = Math.min(x.length, this.length - t);
      this.samples.set(x.subarray(begin, end), t + begin);
      this.used = t + end;
    }
    if (t + 128 >= this.length) this.done();
    return true;
  }
}
registerProcessor('mic', Mic);
