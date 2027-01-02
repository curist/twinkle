# raylib: task lifetimes are not graphics execution affinity

Related: [#86](https://github.com/curist/twinkle/issues/86),
[task scopes and C FFI](resource-task-cffi.md), and
[structured concurrency #25](https://github.com/curist/twinkle/issues/25).

This is a native usage spike, not production compiler or raylib bindings.
It uses raylib 6.0 and the previous explicit owner / real child Task
prototype. The program runs three separate, sequential hidden windows
with actual OpenGL rendering.

## What the app looks like

A game or graphical tool naturally has a long-lived root task holding the
window, common textures, fonts, and maybe the audio device. It has many
shorter-lived scenes, project loads, menus, or previews that own their own
textures and render targets; a scene task returns when it changes scene,
not at the end of a single frame. Worker tasks compute or decode data
and return values. The render provider uploads it on the correct graphics
executor. Example (actual spike API, abbreviated):

```tw
owner.run(fn(root) {
  ctx := render.open(root).unwrap()
  common := ctx.texture(root, 0).unwrap()

  for i in 0..12 {
    color := Task.spawn(fn() { i % 2 }).await()
    owner.run(fn(scene) {
      tex := ctx.texture(scene, color).unwrap()
      target := ctx.target(scene).unwrap()
      for j in 0..4 {
        _ := ctx.frame(common, tex, target).unwrap()
      }
    }).unwrap()
  }
}).unwrap()
```

Each invocation represents a Task. The explicit `Owner` is a temporary
registrar, not a language scope. A production API could take the current
task implicitly (and a parent registrar explicitly when necessary).
The root registers the window first; an owner registers assets only after
creation, so reverse order frees assets before the context. Structured
children must settle before that parent closes its context.

The application can freely copy the provider's `Asset` values, but an
alias to a destroyed texture is expired; no ownership inference or transfer
is needed. `Context` and `Asset` hide native pointers. The tested provider
only accepts operations serially, on one graphics context at a time.

## Actual tests

[Fixture](../../experiments/resources/task-raylib/main.tw),
[provider](../../experiments/resources/task-raylib/render.tw),
and [C shim](../../experiments/resources/task-raylib/native/render.c).
The shim uses raylib directly: generated 16x16 textures, RenderTexture2D
framebuffer, and Begin/EndTextureMode followed by Begin/EndDrawing
to balance the rendering protocol. It checks real GPU readback (software
OpenGL in this environment) at two positions in the target and compares
both pixel colors. No copyrighted or external artwork is used.

- **Scene-owned:** 12 child scene tasks × 4 frames. A common parent
  texture survives every scene; task completion releases each scene's
  texture and render target. The escaped handles reject rendering
  before reaching C. A genuinely nonexistent file causes a load error
  after a successful earlier acquisition; the earlier texture is
  released. A task traps after creating both texture and target and the
  supervisor still releases both. An attempted close with live textures
  is rejected by the native provider.
- **Root only:** 12 sequential texture acquisitions in the root owner.
  Even if the app no longer uses a texture, an ownership registration
  keeps it alive until root completion; all 12 accumulate. This
  negative control runs no frames.
- **Root with replacement slot:** a task-owned asset provider registers a
  single cleanup for a mutable slot rather than registering every
  replacement indefinitely. It creates a new texture before releasing
  an old one, preserves the old texture if a new load fails, invalidates
  the old handle, and rejects an escaped slot whose task has ended.
  Twelve replacements are actually drawn. This is ordinary provider
  state and eager disposal, not a separate scope or a concurrent
  transaction guarantee.

Measured on raylib 6.0's official desktop/GLFW Linux amd64 binary,
Twinkle npm 0.24.0, Node 24.24.0, Zig 0.17.1 at -O2; a private Xorg dummy
display uses Mesa 25.0.7 llvmpipe (OpenGL 4.5 Core). Actual output
(excluding the warnings for the intentionally missing image):

```text
scene-tasks: drops=28 frames=48 peak=3 dispatched=123
root-only: drops=12 frames=0 peak=12 dispatched=37
root-slot: drops=15 frames=12 peak=4 dispatched=56
all raylib task-lifetime assertions passed
```

The native peak counts only the app's Texture / RenderTexture wrappers,
not internal default textures, transient CPU images, or total GPU memory.
The slot temporarily has both old and new textures, then drops to three
live app assets. All three windows close only after all owned assets have
been destroyed. These are lifetime assertions, not frame-rate benchmarks.

## Graphics execution is separate from ownership

raylib's [texture examples](https://github.com/raysan5/raylib/tree/6.0/examples/textures)
initialize the window/context before texture allocation and unload textures
before closing it. GLFW documents [main-thread restrictions](https://www.glfw.org/docs/latest/intro.html#intro_thread_safety)
on window creation/destruction, initialization/termination and event
processing, and a [context can be current on only one thread at a time](https://www.glfw.org/docs/latest/context_guide.html#context_current).
Twinkle native tasks can migrate between OS threads. An owner identifying a
Task does not fix any GL context to the executor that happens to dispose it.

The Linux-only experimental shim starts one dedicated C pthread and
dispatches every raylib operation (including unload and window close)
synchronously to that thread. This ran under the Linux X11 backend;
`dispatched` counts calls made from other threads. It also keeps GLFW
window, context, draw and event polling on the same designated thread.
This is not a portable endorsement of creating a GLFW window on a
background pthread: the published restriction specifically includes the
**process main thread**, notably on macOS. A production provider must
execute the command queue on the actual main OS thread where required
or make a designated root executor/main-thread runtime API available.
A root Task on an ordinary migratable scheduler is not enough.

One coherent model:

- Task lifetime selects **when** a resource must be finalized.
- Resource provider / executor selects **where and how** it is finalized.
- A resource dependency or provider state machine selects **in what order**
  resource use has to stop before release. E.g. children finish; render
  targets, shaders, textures unload; then the window/context closes.
- A frame, texture pass, or shader pass is a short begin/end state
  protocol, not a lifetime owner. Bundle those calls (like the tested
  frame function), or submit an immutable draw-command list. Do not
  spawn one task per BeginDrawing/EndDrawing pair.

The shim serializes the command submission, but an opaque Twinkle
handle uses a Cell null-check and the command has a raw pointer. It does
not pin the asset between validation and dispatch. In production, concurrent
commands and release need handle generations or in-flight counts on the
executor; the fixture uses joined, serial callers and deliberately never
races a frame with disposal. Similarly, close rejects live dependents
rather than invalidating arbitrary children behind their back.

## Audio and other raylib resources

The same ownership API can manage font, model, shader, and audio handles,
but release dependencies differ. raylib's
[stream example](https://github.com/raysan5/raylib/blob/6.0/examples/audio/audio_music_stream.c)
initializes the audio device, acquires the stream, updates it during the
application loop, unloads it, and closes the audio device. An audio player
task could own the stream and update cadence; the parent owns the audio
device. Stop playback and wait for native callbacks/in-flight work before
freeing voice/stream buffers or closing the device. Neither a task's end nor
an FFI return proves audio callbacks are quiescent. No audio device,
playback, callbacks, real input/event-driven game loop, concurrent access,
or macOS main-thread integration was tested. The images were generated
in C and freed as soon as upload completed, a provider-specific temporary
allocation rather than another task.

## Reproduction

With the [official raylib 6.0 archive](https://github.com/raysan5/raylib/releases/tag/6.0)
unpacked outside the repository, set `RAYLIB` to the absolute folder
containing `include` and `lib`. With the pinned compiler and Zig on PATH:

```sh
cd experiments/resources/task-raylib
twk check main.tw
twk lint main.tw owner.tw render.tw
twk fmt main.tw owner.tw render.tw --check
twk build main.tw --native --system x86_64-linux-gnu \
  --c-options "-O2 -I$RAYLIB/include -L$RAYLIB/lib -Wl,-rpath,$RAYLIB/lib" \
  -o /tmp/twinkle-raylib-spike
# Run on a supported Linux X11 display, or use Xvfb if installed:
LIBGL_ALWAYS_SOFTWARE=1 /tmp/twinkle-raylib-spike
```

The explicit glibc system is necessary for the official GNU/Linux binary;
the release compiler defaults to its standalone musl target otherwise.
The measured run used an isolated dummy Xorg display; a normal Linux
display is also suitable. Native Linux is the only verified platform.
The C shim is necessary in the current FFI: Texture2D, RenderTexture2D,
Image, and Color are structs by value and are not expressible directly
in current `extern "c"` signatures.

**Conclusion:** the task-as-lifetime model fits game/scene ownership
without adding a new scope abstraction. It does not remove the need for
an asset cache / replaceable provider state inside a long-lived task, and
it cannot replace a thread-affine executor. Solve those separately from
ordinary Twinkle value semantics.
