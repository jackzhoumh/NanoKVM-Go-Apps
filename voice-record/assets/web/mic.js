/* No audio is forwarded to a local output or the KVM control connection. */
class PcmBlocks extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.limit = options.processorOptions.limit;
    this.width = 0;
    this.index = 0;
  }

  process(inputs) {
    const planes = inputs[0];
    if (!planes?.length) return true;
    const width = Math.min(planes.length, this.limit);
    if (width !== this.width) {
      this.width = width;
      this.samples = new Int16Array(960 * width);
      this.used = 0;
      this.port.postMessage({detected: planes.length});
    }
    for (let i = 0; i < planes[0].length; i++) {
      for (let ch = 0; ch < width; ch++) {
        const sample = width === 1 && planes.length > 1 ?
          (planes[0][i] + planes[1][i]) * 0.5 : planes[ch][i];
        this.samples[this.used++] = Math.max(-32768, Math.min(32767, sample * 32768));
      }
      if (this.used === this.samples.length) {
        this.port.postMessage({index: this.index++, width, samples: this.samples});
        this.used = 0;
      }
    }
    return true;
  }
}
registerProcessor('pcm-blocks', PcmBlocks);
