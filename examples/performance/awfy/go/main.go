package main

func main() {
	benches := []Bench{
		bubbleBench,
		smokeBench,
		mandelbrotBench,
		sieveBench,
		queensBench,
		permuteBench,
		towersBench,
		listBench,
		bounceBench,
		storageBench,
		nbodyBench,
		jsonBench,
	}
	for _, b := range benches {
		RunBench(b)
	}
}
