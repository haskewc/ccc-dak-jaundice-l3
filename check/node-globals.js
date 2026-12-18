export { Buffer } from "buffer"; export const process = { env: {}, nextTick: (f, ...a) => Promise.resolve().then(() => f(...a)), browser: true, version: "" };
