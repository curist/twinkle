pub mod arr;
pub mod core;
pub mod dict;
pub mod str;
pub mod text;
pub mod types;

use crate::wasm::ir::ModuleIR;

/// Return all runtime modules in dependency order (types first).
pub fn all_modules() -> Vec<ModuleIR> {
    vec![
        types::make(),
        arr::make(),
        self::str::make(),
        text::make(),
        dict::make(),
        core::make(),
    ]
}
