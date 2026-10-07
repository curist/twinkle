export const warmup = 2, iters = 10, size = 2000, expected = 2657177200;

function bubble(arr) {
  const n = arr.length;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n - i - 1; j++) {
      if (arr[j] > arr[j + 1]) {
        const t = arr[j];
        arr[j] = arr[j + 1];
        arr[j + 1] = t;
      }
    }
  }
  return arr;
}

export function run(size) {
  const arr = Array.from({ length: size }, (_, i) => (i * i * 48271 + i * 12345 + 67) % size);
  bubble(arr);
  let checksum = 0;
  for (let k = 0; k < size; k++) checksum += k * arr[k];
  return checksum;
}
