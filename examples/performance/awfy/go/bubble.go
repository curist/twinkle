package main

func bubbleSort(arr []int) []int {
	n := len(arr)
	for i := 0; i < n; i++ {
		for j := 0; j < n-i-1; j++ {
			if arr[j] > arr[j+1] {
				arr[j], arr[j+1] = arr[j+1], arr[j]
			}
		}
	}
	return arr
}

func bubbleRun(size int) int {
	arr := make([]int, size)
	for i := 0; i < size; i++ {
		arr[i] = (i*i*48271 + i*12345 + 67) % size
	}
	bubbleSort(arr)
	checksum := 0
	for k := 0; k < size; k++ {
		checksum += k * arr[k]
	}
	return checksum
}

var bubbleBench = Bench{Name: "bubble", Warmup: 2, Iters: 10, Size: 2000, Expected: 2657177200, Run: bubbleRun}
