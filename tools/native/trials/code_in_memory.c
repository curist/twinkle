// Trial: may a program on macOS run code from memory? The results are in docs/plans/machine-code.md.
// Build it with clang, sign copies with `codesign -f -s - -o runtime`, one of them with the entitlement
// com.apple.security.cs.allow-jit, and give each `jit`, `flip` or `split`.
#include <errno.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
static double us(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1e6+t.tv_nsec/1e3;}
typedef int64_t (*fn)(int64_t);
// add x0,x0,#1 ; ret
static const uint32_t code[]={0x91000400,0xd65f03c0};
static void *run(void*f){return (void*)((fn)f)(41);}
static int jit(size_t size,const void*src,size_t n){
  double a=us();
  char*p=mmap(0,size,PROT_READ|PROT_WRITE|PROT_EXEC,MAP_PRIVATE|MAP_ANON|MAP_JIT,-1,0);
  if(p==MAP_FAILED){printf("MAP_JIT refused: %s\n",strerror(errno));return 1;}
  pthread_jit_write_protect_np(0);
  for(size_t i=0;i+n<=size;i+=n) memcpy(p+i,src,n);
  pthread_jit_write_protect_np(1); sys_icache_invalidate(p,size);
  int64_t r=((fn)p)(41), last=((fn)(p+size-n))(41); double b=us();
  pthread_t t; void*o; pthread_create(&t,0,run,p); pthread_join(t,&o);
  printf("MAP_JIT %zu KB: %lld %lld, other thread %lld, %.0f us\n",size>>10,r,last,(int64_t)o,b-a); return 0;
}
static int flip(void){
  char*p=mmap(0,16384,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0); memcpy(p,code,8);
  if(mprotect(p,16384,PROT_READ|PROT_EXEC)){printf("mprotect refused: %s\n",strerror(errno));return 1;}
  sys_icache_invalidate(p,8); printf("write, then mprotect to execute: %lld\n",((fn)p)(41)); return 0;
}
int main(int c,char**v){
  setvbuf(stdout,0,_IONBF,0); char*w=c>1?v[1]:"jit";
  if(!strcmp(w,"jit")) return jit(16384,code,8)|jit(16<<20,code,8);
  if(!strcmp(w,"flip")) return flip();
  if(!strcmp(w,"split")){ // the child compiles, the parent becomes the program
    double a=us(); size_t n=1<<20; char*m=mmap(0,n,PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANON,-1,0);
    pid_t k=fork(); if(!k){for(size_t i=0;i<n;i+=8)memcpy(m+i,code,8);_exit(0);}
    int s; waitpid(k,&s,0); printf("split and wait %.0f us\n",us()-a); return jit(n,m,n);
  }
}
