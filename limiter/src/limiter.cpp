// Kayock Audio stereo gain and sample-peak ceiling (Windows x64 VST2 ABI).
// Real-time path: no allocation, I/O, locks, or calls back into the host.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <new>

using I = std::int32_t;
using IP = std::intptr_t;
struct Effect;
using Dispatch = IP(*)(Effect*,I,I,IP,void*,float);
using Process = void(*)(Effect*,float**,float**,I);
using Set = void(*)(Effect*,I,float);
using Get = float(*)(Effect*,I);
struct Effect {
  I magic;
  Dispatch dispatch;
  Process process;
  Set set;
  Get get;
  I programs, params, inputs, outputs, flags;
  IP reserved1, reserved2;
  I delay, realQuality, offlineQuality;
  float ioRatio;
  void *object, *user;
  I uniqueID, version;
  Process replacing;
  void *doubleReplacing;
  char future[56];
};
static_assert(sizeof(void*)==8 && sizeof(Effect)==192);
static_assert(offsetof(Effect,user)==104 && offsetof(Effect,replacing)==120);
static_assert(std::atomic<float>::is_always_lock_free);

struct State {
  Effect fx{};
  std::atomic<float> gain{1.f};
  std::atomic<float> release{0.0002083116f};
  std::atomic<bool> reset{false};
  float envelope{1.f};
};
constexpr float ceiling = 0.7943282347f; // -2 dBFS sample peak
constexpr float gainMax = 1.995262315f; // +6 dB
static State* state(Effect* e) { return static_cast<State*>(e->object); }
static void str(void* ptr, const char* msg, std::size_t capacity) {
  if (ptr) std::snprintf(static_cast<char*>(ptr), capacity, "%s", msg);
}
static void set(Effect* e,I i,float x) {
  if(i!=0 || !std::isfinite(x)) return;
  const auto normalized=std::clamp(x,0.f,1.f);
  state(e)->gain.store(std::pow(10.f, .3f*normalized),std::memory_order_relaxed);
}
static float get(Effect* e,I i) {
  return i==0 ? std::log10(state(e)->gain.load(std::memory_order_relaxed))/.3f : 0.f;
}
static void render(Effect* e,float** in,float** out,I frames) {
  if(frames<=0 || !out || !out[0] || !out[1]) return;
  State* s=state(e);
  float env=s->reset.exchange(false,std::memory_order_relaxed) ? 1.f : s->envelope;
  const float a=std::clamp(s->gain.load(std::memory_order_relaxed),1.f,gainMax);
  const float rel=s->release.load(std::memory_order_relaxed);
  for(I i=0;i<frames;++i) {
    float l=in&&in[0]?in[0][i]:0.f;
    float r=in&&in[1]?in[1][i]:0.f;
    l=std::isfinite(l)?a*std::clamp(l,-16.f,16.f):0.f;
    r=std::isfinite(r)?a*std::clamp(r,-16.f,16.f):0.f;
    const float peak=std::max(std::abs(l),std::abs(r));
    const float target=peak>ceiling?ceiling/peak:1.f;
    env=std::min(target,env+(1.f-env)*rel);
    out[0][i]=std::clamp(l*env,-ceiling,ceiling);
    out[1][i]=std::clamp(r*env,-ceiling,ceiling);
  }
  s->envelope=env;
}
static IP dispatch(Effect* e,I op,I index,IP value,void* ptr,float f) {
  switch(op) {
  case 0: return 1; // open
  case 1: delete state(e); return 1;
  case 6: if(index==0){str(ptr,"dB",8);return 1;} return 0;
  case 7: if(ptr&&index==0){std::snprintf(static_cast<char*>(ptr),8,"%.1f",6.f*get(e,0));return 1;} return 0;
  case 8: if(index==0){str(ptr,"Gain",8);return 1;} return 0;
  case 10:
    if(std::isfinite(f)&&f>=8000.f&&f<=384000.f){
      state(e)->release.store(-std::expm1(-1.f/(.10f*f)),std::memory_order_relaxed);
    }
    return 1;
  case 11: return 1;
  case 12: state(e)->reset.store(true,std::memory_order_relaxed); return 1;
  case 25: return 0;
  case 26: return index==0;
  case 35: return 1;
  case 45: str(ptr,"Kayock Limiter",32); return 1;
  case 47: str(ptr,"Kayock Audio",64);return 1;
  case 48: str(ptr,"Kayock Limiter",64);return 1;
  case 49: return 100;
  case 51:
    if(!ptr) return 0;
    return std::strcmp(static_cast<const char*>(ptr),"plugAsChannelInsert")==0 ? 1 : 0;
  case 58: return 2400;
  case 71: case 72: return 1;
  default: (void)value; return 0;
  }
}
extern "C" __declspec(dllexport) Effect* VSTPluginMain(Dispatch host) {
  if(!host || host(nullptr,1,0,0,nullptr,0)<1) return nullptr;
  auto* s=new(std::nothrow) State;
  if(!s) return nullptr;
  auto& f=s->fx;
  f.magic=0x56737450; f.dispatch=dispatch; f.process=render; f.set=set; f.get=get;
  f.programs=1; f.params=1; f.inputs=2; f.outputs=2; f.flags=16;
  f.ioRatio=1; f.object=s; f.uniqueID=0x4B594C4D; f.version=100; f.replacing=render;
  return &f;
}
