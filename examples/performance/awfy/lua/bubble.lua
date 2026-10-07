return {
  warmup = 2,
  iters = 10,
  size = 2000,
  expected = 2657177200,
  run = function(size)
    local arr = {}
    for i = 0, size - 1 do
      arr[i] = (i * i * 48271 + i * 12345 + 67) % size
    end
    local n = size
    for i = 0, n - 1 do
      for j = 0, n - i - 2 do
        if arr[j] > arr[j + 1] then
          arr[j], arr[j + 1] = arr[j + 1], arr[j]
        end
      end
    end
    local checksum = 0
    for k = 0, size - 1 do
      checksum = checksum + k * arr[k]
    end
    return checksum
  end,
}
