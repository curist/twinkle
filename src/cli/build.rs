use std::fs;
#[cfg(test)]
use std::path::Path;
use std::path::PathBuf;

use anyhow::{Context, Result, anyhow, bail};

use crate::codegen::emit::emit_user_module;
use crate::runtime;
use crate::wasm::binary::emit_wasm;
use crate::wasm::emit::emit_wat;
use crate::wasm::linker::{LinkError, link_with_extern_modules};

pub fn build_file(file_path: &str, output: Option<&str>, emit_wat_sidecar: bool) -> Result<()> {
    // A one-shot CLI build compiles each module exactly once, so the query
    // stage cache never serves a hit — disable its stores to skip cloning every
    // stage artifact into a table that is never read.
    crate::query::cache::set_cache_puts_enabled(false);

    let linked = build_linked_module(file_path)?;
    let plan = resolve_output_plan(file_path, output, emit_wat_sidecar)?;

    if let Some(out_path) = &plan.wat_out {
        let text = emit_wat(&linked);
        fs::write(out_path, &text)
            .with_context(|| format!("failed to write WAT output '{}'", out_path.display()))?;
    }

    if let Some(out_path) = &plan.wasm_out {
        let bytes = emit_wasm(&linked);
        fs::write(out_path, bytes)
            .with_context(|| format!("failed to write Wasm output '{}'", out_path.display()))?;
    }

    crate::timing::dump_accumulated();

    println!("Building: {}", file_path);
    if let Some(out_path) = &plan.wasm_out {
        println!("Wasm output: {}", out_path.display());
    }
    if let Some(out_path) = &plan.wat_out {
        println!("WAT output: {}", out_path.display());
    }

    Ok(())
}

pub fn build_wat(file_path: &str) -> Result<String> {
    let linked = build_linked_module(file_path)?;
    Ok(emit_wat(&linked))
}

fn build_linked_module(file_path: &str) -> Result<crate::wasm::linker::LinkedModuleIR> {
    let pipeline = crate::backend_pipeline::compile_backend_opt(file_path)?;
    crate::timing::timed("link-emit-ir", || {
        build_linked_module_from_optimized(&pipeline.core_module, &pipeline.optimized_anf_module)
    })
}

fn build_linked_module_from_optimized(
    core_module: &crate::ir::core::CoreModule,
    optimized_anf_module: &crate::ir::anf::AnfModule,
) -> Result<crate::wasm::linker::LinkedModuleIR> {
    let user_module = emit_user_module(optimized_anf_module, &core_module.type_env);
    let mut modules = runtime::all_modules();
    modules.push(user_module);

    let extern_modules: std::collections::HashSet<String> = optimized_anf_module
        .extern_imports
        .values()
        .map(|ext| ext.wasm_module.clone())
        .collect();
    link_with_extern_modules(modules, None, &extern_modules).map_err(format_link_errors)
}

/// Build WAT from an already-compiled CoreModule (useful for source-map compilation tests).
pub fn build_wat_from_core_module(core_module: crate::ir::core::CoreModule) -> Result<String> {
    let core_module = crate::ir::monomorphize(core_module);
    let anf_module = crate::ir::lower_anf::lower_module(&core_module);
    crate::ir::anf::verify::verify_module_or_panic(&anf_module, "post-lowering");
    let optimized_anf_module = crate::opt::optimize_module(anf_module);
    crate::ir::anf::verify::verify_module_or_panic(&optimized_anf_module, "post-optimization");
    let linked = build_linked_module_from_optimized(&core_module, &optimized_anf_module)?;
    Ok(emit_wat(&linked))
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct BuildOutputPlan {
    wasm_out: Option<PathBuf>,
    wat_out: Option<PathBuf>,
}

fn resolve_output_plan(
    file_path: &str,
    output: Option<&str>,
    emit_wat: bool,
) -> Result<BuildOutputPlan> {
    let out = match output {
        Some(path) => PathBuf::from(path),
        None => PathBuf::from(file_path).with_extension("wasm"),
    };
    match out.extension().and_then(|ext| ext.to_str()) {
        Some("wat") => Ok(BuildOutputPlan {
            wasm_out: None,
            wat_out: Some(out),
        }),
        Some("wasm") | None => Ok(BuildOutputPlan {
            wat_out: emit_wat.then(|| out.with_extension("wat")),
            wasm_out: Some(out),
        }),
        Some(ext) => bail!(
            "unsupported output extension '.{}' (use .wasm or .wat)",
            ext
        ),
    }
}

fn format_link_errors(errors: Vec<LinkError>) -> anyhow::Error {
    let msgs = errors
        .iter()
        .map(std::string::ToString::to_string)
        .collect::<Vec<_>>()
        .join("\n");
    anyhow!("link errors:\n{msgs}")
}

#[cfg(test)]
fn assemble_wat_to_wasm(wat: &str, wasm_out: &Path) -> Result<()> {
    let wasm_bytes =
        wat::parse_str(wat).context("failed to assemble WAT to Wasm bytes using wat crate")?;
    fs::write(wasm_out, wasm_bytes)
        .with_context(|| format!("failed to write Wasm output '{}'", wasm_out.display()))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn build_wat_for_smoke_fixtures_contains_module_and_start() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        for fixture in [
            "hello.tw",
            "arithmetic.tw",
            "records.tw",
            "closures.tw",
            "for_break.tw",
            "capability_records.tw",
        ] {
            let path = root.join("tests/run").join(fixture);
            let wat = build_wat(path.to_str().unwrap())
                .unwrap_or_else(|e| panic!("build_wat failed for {}: {e}", path.display()));
            assert!(wat.contains("(module"), "missing module for {}", fixture);
            assert!(
                wat.contains("(export \"__twinkle_start\""),
                "missing linked start export for {}",
                fixture
            );
            assert!(
                wat.contains("$user__func_"),
                "missing user function for {}",
                fixture
            );
        }
    }

    #[test]
    fn resolve_output_defaults_to_wasm() {
        let out =
            resolve_output_plan("tests/run/hello.tw", None, false).expect("path resolution failed");
        assert_eq!(
            out,
            BuildOutputPlan {
                wasm_out: Some(PathBuf::from("tests/run/hello.wasm")),
                wat_out: None,
            }
        );
    }

    #[test]
    fn resolve_output_accepts_wat_and_wasm() {
        assert_eq!(
            resolve_output_plan("tests/run/hello.tw", Some("out.wat"), false).expect("wat output"),
            BuildOutputPlan {
                wasm_out: None,
                wat_out: Some(PathBuf::from("out.wat")),
            }
        );
        assert_eq!(
            resolve_output_plan("tests/run/hello.tw", Some("out.wasm"), false)
                .expect("wasm output"),
            BuildOutputPlan {
                wasm_out: Some(PathBuf::from("out.wasm")),
                wat_out: None,
            }
        );
    }

    #[test]
    fn resolve_output_rejects_unsupported_extension() {
        let err = resolve_output_plan("tests/run/hello.tw", Some("out.txt"), false).unwrap_err();
        assert!(
            err.to_string()
                .contains("unsupported output extension '.txt'"),
            "unexpected error: {err}"
        );
    }

    #[test]
    fn resolve_output_emits_wat_sidecar_for_wasm_targets() {
        assert_eq!(
            resolve_output_plan("tests/run/hello.tw", None, true).expect("default output"),
            BuildOutputPlan {
                wasm_out: Some(PathBuf::from("tests/run/hello.wasm")),
                wat_out: Some(PathBuf::from("tests/run/hello.wat")),
            }
        );
        assert_eq!(
            resolve_output_plan("tests/run/hello.tw", Some("custom.wasm"), true)
                .expect("custom wasm output"),
            BuildOutputPlan {
                wasm_out: Some(PathBuf::from("custom.wasm")),
                wat_out: Some(PathBuf::from("custom.wat")),
            }
        );
    }

    #[test]
    fn build_wat_extern_fn_emits_imports() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let path = root.join("tests/run/extern_fn.tw");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for extern_fn.tw: {e}"));

        // Each extern declaration should produce a WASM import
        assert!(
            wat.contains(r#"(import "console" "log""#),
            "missing console.log import in WAT:\n{wat}"
        );
        assert!(
            wat.contains(r#"(import "math" "add""#),
            "missing math.add import in WAT:\n{wat}"
        );
        // Explicit env module import
        assert!(
            wat.contains(r#"(import "env" "env_helper""#),
            "missing env.env_helper import in WAT:\n{wat}"
        );
    }

    #[test]
    fn build_wat_extern_fn_emits_unused_imports() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let path = root.join("tests/run/extern_fn_unused.tw");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for extern_fn_unused.tw: {e}"));

        assert!(
            wat.contains(r#"(import "unused" "ping""#),
            "missing unused.ping import in WAT:\n{wat}"
        );
    }

    #[test]
    fn build_wat_task_ops_emit_jspi_abi() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "twinkle-task-stage0-{}-{stamp}.tw",
            std::process::id()
        ));
        fs::write(
            &path,
            "use @std.io.stdin\nuse @std.time\n\nt := Task.spawn(fn() Int {\n  Task.yield()\n  time.sleep(1)\n  42\n})\nbytes := stdin.read_chunk(1)\nbytes.len() + Task.await(t)\n",
        )
        .expect("write task smoke source");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for task smoke: {e}"));
        let _ = fs::remove_file(&path);

        assert!(
            wat.contains(r#"(import "task" "task_create""#),
            "missing task_create import"
        );
        assert!(
            wat.contains(r#"(import "task" "suspend_await""#),
            "missing suspend_await import"
        );
        assert!(
            wat.contains(r#"(import "task" "suspend_yield""#),
            "missing suspend_yield import"
        );
        assert!(
            wat.contains(r#"(import "twinkle_runtime" "sleep""#),
            "missing twinkle_runtime.sleep import"
        );
        assert!(
            wat.contains(r#"(import "twinkle_runtime" "stdin_read_chunk""#),
            "missing twinkle_runtime.stdin_read_chunk import"
        );
        assert!(
            !wat.contains(r#"(import "task" "suspend_sleep""#),
            "sleep should import twinkle_runtime.sleep, not task.suspend_sleep"
        );
        assert!(
            !wat.contains(r#"(import "task" "suspend_read_stdin""#),
            "stdin should import host.stdin_read_chunk, not task.suspend_read_stdin"
        );
        assert!(
            wat.contains("(export \"__task_run\""),
            "missing __task_run export"
        );
        assert!(
            wat.contains("$rt_types__Task"),
            "missing id-based Task handle type"
        );
        wat::parse_str(&wat).expect("task ABI WAT should assemble");
    }

    #[test]
    fn build_wat_channel_send_wraps_the_host_discriminant_as_result() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "twinkle-channel-send-stage0-{}-{stamp}.tw",
            std::process::id()
        ));
        fs::write(
            &path,
            "ch: Channel<Int> = Channel.bounded(1)\nresult: Result<Void, SendError> = ch.send(1)\ncase result {\n  .Ok(_) => println(\"sent\"),\n  .Err(.Closed) => println(\"closed\"),\n}\n",
        )
        .expect("write channel send smoke source");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for channel send smoke: {e}"));
        let _ = fs::remove_file(&path);

        assert!(
            wat.contains(r#"(import "task" "channel_send""#),
            "missing channel_send import"
        );
        assert!(
            wat.contains("$user__result__Void__T11"),
            "missing Result<Void, SendError> layout"
        );
        assert!(
            wat.contains("i32.const 11"),
            "missing SendError type discriminant"
        );
        wat::parse_str(&wat).expect("channel send Result WAT should assemble");
    }

    #[test]
    fn build_wat_extern_types_validate_and_cross_anyref_boundaries() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let path = root.join("tests/run/extern_types.tw");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for extern_types.tw: {e}"));

        assert!(
            wat.contains(r#"(import "dom" "get_element""#),
            "missing dom.get_element import in WAT:\n{wat}"
        );
        assert!(
            wat.contains(r#"(import "dom" "append_child""#),
            "missing dom.append_child import in WAT:\n{wat}"
        );
        assert!(
            wat.contains("(ref extern)"),
            "extern type should lower to non-null ref extern:\n{wat}"
        );
        assert!(
            wat.contains("any.convert_extern"),
            "storing extern refs in Vector should convert externref to anyref:\n{wat}"
        );
        assert!(
            wat.contains("extern.convert_any"),
            "loading extern refs from Vector should convert anyref to externref:\n{wat}"
        );

        wat::parse_str(&wat).expect("extern type WAT should assemble");
    }

    #[test]
    fn build_wat_extern_types_nullable_option_externref() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let path = root.join("tests/run/extern_types_nullable.tw");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for extern_types_nullable.tw: {e}"));

        // Import returning Element? should use nullable externref at the boundary
        assert!(
            wat.contains(r#"(import "dom" "query_selector""#),
            "missing dom.query_selector import in WAT:\n{wat}"
        );
        assert!(
            wat.contains("(result (ref null extern))"),
            "extern fn returning Element? should have nullable externref result:\n{wat}"
        );

        // Bridge function wraps nullable externref into Variant
        assert!(
            wat.contains("any.convert_extern"),
            "bridge should convert externref to anyref for Variant payload:\n{wat}"
        );

        wat::parse_str(&wat).expect("nullable extern type WAT should assemble");
    }

    #[test]
    fn assemble_wat_to_wasm_writes_binary_module() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let out = std::env::temp_dir().join(format!(
            "twinkle-build-test-{}-{stamp}.wasm",
            std::process::id()
        ));
        assemble_wat_to_wasm("(module)", &out).expect("assemble should succeed");
        let bytes = fs::read(&out).expect("wasm output should exist");
        let _ = fs::remove_file(&out);
        assert!(bytes.starts_with(b"\0asm"), "missing wasm magic header");
    }

    #[test]
    fn build_file_wasm_uses_binary_emitter() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let input = root.join("tests/run/hello.tw");
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let out = std::env::temp_dir().join(format!(
            "twinkle-direct-build-test-{}-{stamp}.wasm",
            std::process::id()
        ));
        build_file(input.to_str().unwrap(), Some(out.to_str().unwrap()), false)
            .expect("direct wasm build should succeed");
        let bytes = fs::read(&out).expect("wasm output should exist");
        let _ = fs::remove_file(&out);
        assert!(bytes.starts_with(b"\0asm"), "missing wasm magic header");
    }

    /// Split WAT text into individual `(func ...)` blocks by detecting lines
    /// that start with exactly two spaces followed by `(func $`.
    fn split_wat_func_blocks(wat: &str) -> Vec<String> {
        let lines: Vec<&str> = wat.lines().collect();
        let mut blocks = Vec::new();
        let mut current: Vec<&str> = Vec::new();
        for line in &lines {
            if line.starts_with("  (func $") && !current.is_empty() {
                blocks.push(current.join("\n"));
                current.clear();
            }
            current.push(line);
        }
        if !current.is_empty() {
            blocks.push(current.join("\n"));
        }
        blocks
    }

    #[test]
    fn extern_byte_vector_crosses_as_packed_bytes() {
        use std::time::{SystemTime, UNIX_EPOCH};

        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "twinkle-extern-vec-{}-{stamp}.tw",
            std::process::id()
        ));
        fs::write(
            &path,
            "extern twinkle_runtime {\n  fn echo_bytes(xs: Vector<Byte>) Vector<Byte>\n}\npub fn go(xs: Vector<Byte>) Vector<Byte> { twinkle_runtime.echo_bytes(xs) }\ngo([1, 2, 3])\n",
        )
        .expect("write extern vec source");
        let wat = build_wat(path.to_str().unwrap())
            .unwrap_or_else(|e| panic!("build_wat failed for extern vec boundary: {e}"));
        let _ = fs::remove_file(&path);

        // Import must declare packed bytes (not $PVec) for both param and result
        assert!(
            wat.contains(
                "(func (param (ref null $rt_types__Bytes)) (result (ref null $rt_types__Bytes)))"
            ),
            "extern import functype must use packed bytes for Vector<Byte> param/result:\n{wat}"
        );

        // Find the call symbol for the echo_bytes import (e.g. $user__func_169).
        // The import line looks like:
        //   (import "twinkle_runtime" "echo_bytes" (func $<sym> ...))
        let echo_sym = wat
            .lines()
            .find(|l| l.contains("echo_bytes"))
            .and_then(|l| {
                // extract the $<sym> token following "(func "
                let after = l.split("(func ").nth(1)?;
                after
                    .split_whitespace()
                    .next()
                    .map(|s| s.trim_end_matches(')'))
            })
            .unwrap_or_else(|| panic!("could not find echo_bytes import line in WAT:\n{wat}"));

        // Find the function block that calls the echo_bytes import symbol and verify
        // it also contains marshalling from and to $PVec — in the same function, not just
        // anywhere in the module (which would include rt.arr internal functions).
        let func_blocks = split_wat_func_blocks(&wat);
        let call_needle = format!("call {echo_sym}");
        let caller_block = func_blocks.iter().find(|b| b.contains(&call_needle));
        let caller = caller_block
            .unwrap_or_else(|| panic!("no function block calls {echo_sym} in WAT:\n{wat}"));

        assert!(
            caller.contains("rt_arr__to_bytes"),
            "function calling echo_bytes must emit rt_arr__to_bytes before the call:\n{caller}"
        );
        assert!(
            caller.contains("rt_arr__from_bytes"),
            "function calling echo_bytes must emit rt_arr__from_bytes after the call:\n{caller}"
        );

        wat::parse_str(&wat).expect("extern vec boundary WAT should assemble");
    }
}
