# Exports registered once

**Status: done.** What a module exports is kept in one place. A module that imports it gets a small table of names, and no copies. How it works now is in
[the design of modules](../../design/module.md#what-an-importer-gets). A check of the compiler with itself needs 44 % fewer instructions than before steps 2 to 4, and a build 12 % fewer.

What became different from the design below:

- `ModuleExports` has the types and functions of its module, and `rests_on` is a list of paths. `ResolvedEnv.known` has the tables of all modules that a value can lead to.
- There is no `Names` type. `function_bindings`, `type_bindings` and `value_bindings` are the names, and the prelude is bound in them once for all modules. What a module imports or declares replaces that.
- The members of a cycle get the tables of all others in the cycle at once (`with_modules_of_cycle`), and `with_signature` changes a result in the table of its module.
- An environment knows more types than a value of the module can have, since it gets each module as a whole. Where that matters, in the lists of an editor, `types_in_reach` leaves out the others.

The text below is the plan as it was.

## What is repeated today

Each module is parsed, checked and lowered once. But before that, `build_import_env` makes an environment with an entry for everything that the module could reach.
Counted for a build of the compiler, which has 385 modules:

| | Entries in all environments | Different ones |
| --- | --- | --- |
| Functions | 366,133 | 1,891 public functions of modules |
| Types | 52,696 | 606 public types |
| Names of functions that code can write | 64,650 | |
| Functions of other modules that are called at all | 4,354 | |

Most of it comes from *support* functions and types: what a module does not declare, but what the types in its signatures lead to, such as the methods of a type from a third module.
The modules publish 1,891 functions of their own and 35,484 support functions, 606 types of their own and 29,608 support types.

It is paid for four times. In millions of instructions, of 8,610 for a check (loading, parsing, checking, publishing) and 2,607 for lowering:

| Where | Instructions | How it is known |
| --- | --- | --- |
| Building the environments: selective imports 1,568, prelude 553, whole modules 519, the rest around them | 2,825 | counted |
| Collecting the exports again, with the support functions (`extract_exports_for_module`) | about 700 | share of samples in publishing, which is 1,309 |
| The fingerprint of the exports, over all of them | about 350 | the same |
| Lowering: a number for each function in the environment, 431,332 names in `func_table` | about 1,300 | half of the samples in lowering |

So a third of a check builds environments. The sums are what these places cost today, so they are a limit for what can be saved, not a forecast.

## Why there are copies

- **Not for the types.** Their ids are given out once for the whole program. In 7,822 merges no type got another id. The code that gives them others (`plan_export_type_ids`, `remap_function_sig`) does nothing now.
- **For the name.** `FunctionSig.name` is the name that the importer uses, such as `alias.name` or `vector$map`. So each importer needs a signature of its own, only to hold another name.
- **For the lookup.** The checker only finds what is in its environment. So all that a type could lead to has to be put there first.

A function already has an identity: its module and its name there (`FunctionOrigin`). It is only kept beside the copies.

## Design

```tw
// What a module says about itself, and only about itself.
type ModuleInterface = .{
  path: String,
  types: Dict<Int, TypeEntry>,          // by id, also those that are not public but occur in signatures
  functions: Dict<String, FunctionSig>, // by the name in this module
  values: Dict<String, MonoType>,
  methods: Dict<Int, Vector<MethodEntry>>,
  rests_on: Dict<String, ModuleInterface>, // the modules whose types occur here, by path
  ...
}

// What the code of a module can write.
type Names = .{ functions: Dict<String, FunctionOrigin>, types: Dict<String, TypeId>, ... }

type ResolvedEnv = .{
  own: ...,                             // what the module declares. Only this changes while it is checked
  names: Names,                         // from its imports
  prelude: Names,                       // one table for all modules
  known: Dict<String, ModuleInterface>, // the imports, and what they rest on
}
```

A signature is found in two steps: a name leads to an identity, and that to the signature in the interface of its module. A method of a type is found in the interface of the module that declares the type.

| Question | Answer |
| --- | --- |
| Shadowing | A name is looked up in what the module declares, then in its imports, then in the prelude. That order replaces the rules in `merge_prelude_exports`, `lacks_prelude_function` and `prelude_internal_function_name` |
| The prelude | A module like others, whose names are the last table. Its methods lead to functions by identity, so names such as `vector$map` are not needed |
| Re-exports | A public alias of a type leads to the id of the type, and methods follow the id. As now, a function is not exported again |
| Types of modules that are not imported | Reached through `rests_on`. Values can be shared, so this is a reference and not a copy. At most all modules below: 20,597 entries for all modules together, where there are 7,738 imports |
| Cycles | Inside a cycle the interfaces are not finished. Its members share one table of unfinished ones, which is replaced once after each round, and not in the environment of each member (`with_methods_of_cycle`, `with_types_of_cycle`). `rests_on` does not contain members of the same cycle, so it never leads back |
| Errors that name types | Own and imported types by the name that the module writes, as now. For a type that no import names, today's text depends on which import came first (`merged_export_type_name`). These messages need tests **before** the change |
| Opaque types | `functions_for_opaque` asks the interface of the type's module, and does not search all functions |
| Language server | Completion after `module.` lists the interface, and after a value its methods. It keeps environments for open files, which become much smaller |
| Several tasks | A module gets the finished interfaces of its imports from `parts.after`, as now, and all others through them. No table is shared and changed |
| Checked again or not | The fingerprint covers what the module declares and the fingerprints of what it rests on. Two numbers for each interface, one for the types with their methods and one for everything. Otherwise a new function would have more modules checked again than today |
| [Compiling by module](../per-module-compilation.md) | An interface stands for itself. On disk `rests_on` is a list of paths with fingerprints, and an id of a type is its module and name |

## Steps

Each is useful alone and gives the same bytes.

1. **Lowering numbers a function when it is first called**, not each one that could be. **Done**, see `find_func` in `lower_core/context.tw`. On V8 17 MB less are alive after lowering. Together with places in one
   number, a build takes 1,800 million instructions less than before.
2. **A signature has the name of its own module.** The environment gets `names`, and the registered functions are found by identity. Importers share the signatures. The code that changes ids goes away.
3. **The prelude is one table for all**, looked at last. 5,600 of the 7,822 merges go away.
4. **An interface has only what its module declares.** The checker finds the rest through `rests_on`. Support functions and types go away, with them most of publishing and fingerprints.

Agreed for the steps that are left:

- They start when no other branch changes the checker, the resolver or `module_compiler.tw`.
- Before step 2, tests for the errors that name a type which is not imported. Where the text depends on the order of imports today, it becomes the one that helps the reader most.
- An identity is a type of its own. A written name is a `String`, so the compiler finds each place where the two are mixed up. If the loops over all functions do not become clearer, the work stops and is
  shown to the author.
- One place says who may look into `known` and who into `rests_on`: the checker can reach a type that is not imported, a name in the code never can.
- After each step the count is repeated, and only what brings what was expected stays.

Step 2 is the large one: about 170 places look up a function or a type by name or id, nearly all through functions of the resolver, which keep their names. About 25 loops go over all functions or types of an
environment. For each of them it has to be decided whether it means those of the module itself.

What could make the code harder to read: two kinds of lookups, for names and for identities. If the types do not keep them apart by themselves, the design is wrong.

Mistakes to build in once and see noticed: the prelude before an import, a method of a type from a module that is not imported, a fingerprint without what it rests on, a member of a cycle that sees an old table.
