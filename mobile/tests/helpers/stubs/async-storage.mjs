// In-memory AsyncStorage. `failing` simulates unavailable storage.
const data = new Map();
export const state = { failing: false };
const check = () => {
  if (state.failing) throw new Error('storage unavailable');
};
export default {
  getItem: async (k) => (check(), data.has(k) ? data.get(k) : null),
  setItem: async (k, v) => (check(), void data.set(k, v)),
  removeItem: async (k) => (check(), void data.delete(k)),
};
