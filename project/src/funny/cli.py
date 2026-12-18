"""
CLI & Execution Harness for Funny Compiler.
Usage:
  python -m funny.cli compile <file.funny> [-o build/] [--runtime-asserts] [--pojo-returns] [--emit-llvm] [--verify]
  python -m funny.cli run <file.funny> --func <name> [--args 10 20] [--runtime-asserts] [--pojo-returns]
  python -m funny.cli tv-demo
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import List

from .lexer import tokenize
from .parser import Parser
from .sema import SemanticAnalyzer
from .ir import IRGenerator, optimize_ir_function
from .codegen_jvm import JVMCodeGenerator
from .codegen_llvm import LLVMCodeGenerator
from .vc_smt import WPVerifier, has_verification_annotations
from .translation_validation import run_demo_validations


def compile_funny_source(
    source: str,
    module_name: str,
    out_dir: str,
    runtime_asserts: bool = False,
    pojo_returns: bool = False,
    emit_llvm: bool = False,
    optimize: bool = True,
):
    tokens = tokenize(source)
    parser = Parser(tokens)
    module = parser.parse_module(module_name)

    sema = SemanticAnalyzer()
    sym_tables = sema.analyze_module(module)

    ir_gen = IRGenerator(sema.functions, runtime_asserts=runtime_asserts)
    ir_funcs = []
    for fn in module.functions:
        ir_fn = ir_gen.lower_function(fn, sym_tables[fn.name])
        if optimize:
            ir_fn = optimize_ir_function(ir_fn)
        ir_funcs.append(ir_fn)

    jvm_gen = JVMCodeGenerator(module_name, use_pojo_returns=pojo_returns)
    artifacts = jvm_gen.compile_module(ir_funcs)

    os.makedirs(out_dir, exist_ok=True)
    main_class_path = os.path.join(out_dir, f"{module_name}.class")
    with open(main_class_path, "wb") as f:
        f.write(artifacts.main_class_bytes)

    jasmin_path = os.path.join(out_dir, f"{module_name}.j")
    with open(jasmin_path, "w", encoding="utf-8") as f:
        f.write(artifacts.main_jasmin)

    for extra_cls, extra_bytes in artifacts.extra_classes.items():
        with open(os.path.join(out_dir, f"{extra_cls}.class"), "wb") as f:
            f.write(extra_bytes)

    if emit_llvm:
        llvm_gen = LLVMCodeGenerator(module_name)
        llvm_code = llvm_gen.generate_module(ir_funcs)
        with open(os.path.join(out_dir, f"{module_name}.ll"), "w", encoding="utf-8") as f:
            f.write(llvm_code)

    return module, sym_tables, ir_funcs, artifacts


def ensure_runtime_compiled(runtime_src_dir: str, out_dir: str):
    target_class = os.path.join(out_dir, "funny", "runtime", "ImmutableIntArray.class")
    if not os.path.exists(target_class):
        os.makedirs(out_dir, exist_ok=True)
        java_file = os.path.join(runtime_src_dir, "funny", "runtime", "ImmutableIntArray.java")
        subprocess.run(["javac", "-d", out_dir, java_file], check=True)


def run_on_jvm(out_dir: str, module_name: str, func_name: str, args: List[str]) -> subprocess.CompletedProcess:
    runner_java = os.path.join(out_dir, "FunnyRunner.java")
    runner_code = """
import java.lang.reflect.*;
import java.util.*;
import funny.runtime.ImmutableIntArray;

public class FunnyRunner {
    public static void main(String[] args) throws Throwable {
        String clsName = args[0];
        String methodName = args[1];
        Class<?> cls = Class.forName(clsName);
        Method target = null;
        for (Method m : cls.getDeclaredMethods()) {
            if (m.getName().equals(methodName)) {
                target = m;
                break;
            }
        }
        if (target == null) {
            throw new RuntimeException("Method not found: " + methodName);
        }
        Class<?>[] pTypes = target.getParameterTypes();
        Object[] callArgs = new Object[pTypes.length];
        for (int i = 0; i < pTypes.length; i++) {
            String raw = args[i + 2];
            if (pTypes[i] == int.class) {
                callArgs[i] = Integer.parseInt(raw);
            } else if (pTypes[i] == boolean.class) {
                callArgs[i] = Boolean.parseBoolean(raw);
            } else if (pTypes[i] == ImmutableIntArray.class) {
                String trimmed = raw.trim();
                if (!trimmed.startsWith("[") || !trimmed.endsWith("]")) {
                    throw new IllegalArgumentException("Expected array literal like [1,2,3], got: " + raw);
                }
                String inner = trimmed.substring(1, trimmed.length() - 1).trim();
                if (inner.isEmpty()) {
                    callArgs[i] = ImmutableIntArray.copyOf(new int[0]);
                } else {
                    String[] parts = inner.split(",");
                    int[] arr = new int[parts.length];
                    for (int j = 0; j < parts.length; j++) {
                        arr[j] = Integer.parseInt(parts[j].trim());
                    }
                    callArgs[i] = ImmutableIntArray.copyOf(arr);
                }
            }
        }
        try {
            Object res = target.invoke(null, callArgs);
            if (res == null) {
                System.out.println("void");
            } else if (res instanceof int[]) {
                System.out.println(Arrays.toString((int[]) res));
            } else if (res instanceof Object[]) {
                System.out.println(Arrays.deepToString((Object[]) res));
            } else if (res.getClass().getName().contains("$Tuple_")) {
                Field[] fields = res.getClass().getDeclaredFields();
                List<Object> vals = new ArrayList<>();
                for (Field f : fields) vals.add(f.get(res));
                System.out.println(vals.toString());
            } else {
                System.out.println(res);
            }
        } catch (InvocationTargetException ite) {
            throw ite.getTargetException();
        }
    }
}
"""
    with open(runner_java, "w", encoding="utf-8") as f:
        f.write(runner_code)
    subprocess.run(["javac", "-cp", out_dir, "-d", out_dir, runner_java], check=True)
    return subprocess.run(
        ["java", "-cp", out_dir, "FunnyRunner", module_name, func_name, *args],
        text=True,
        capture_output=True,
    )


def main():
    ap = argparse.ArgumentParser(description="Funny Language Compiler for JVM")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c_cmd = sub.add_parser("compile", help="Compile .funny to JVM .class")
    c_cmd.add_argument("source", help="Path to .funny file")
    c_cmd.add_argument("-o", "--out", default="build", help="Output directory")
    c_cmd.add_argument("--runtime-asserts", action="store_true", help="Emit runtime checks for assert/assume/contracts")
    c_cmd.add_argument("--pojo-returns", action="store_true", help="Use generated POJO classes for multi-value returns")
    c_cmd.add_argument("--emit-llvm", action="store_true", help="Also emit LLVM IR (.ll)")
    c_cmd.add_argument("--verify", action="store_true", help="Run WP + Z3 contract verification")
    c_cmd.add_argument("--smt-dir", help="Write generated verification conditions as .smt2 files")

    r_cmd = sub.add_parser("run", help="Compile and run a Funny function on JVM")
    r_cmd.add_argument("source", help="Path to .funny file")
    r_cmd.add_argument("--func", required=True, help="Function name to invoke")
    r_cmd.add_argument("--args", nargs="*", default=[], help="Arguments (e.g. 10 true [1,2,3])")
    r_cmd.add_argument("-o", "--out", default="build", help="Output directory")
    r_cmd.add_argument("--runtime-asserts", action="store_true")
    r_cmd.add_argument("--pojo-returns", action="store_true")

    tv_cmd = sub.add_parser("tv-demo", help="Run Translation Validation (SMT) demo")
    tv_cmd.add_argument("--smt-dir", help="Write generated translation-validation queries as .smt2 files")

    args = ap.parse_args()
    project_root = Path(__file__).resolve().parents[2]
    runtime_dir = str(project_root / "runtime")

    if args.cmd == "tv-demo":
        results = run_demo_validations()
        expected_statuses = ["unsat", "unsat", "sat"]
        failed = len(results) != len(expected_statuses)
        if args.smt_dir:
            smt_dir = Path(args.smt_dir)
            smt_dir.mkdir(parents=True, exist_ok=True)
        for index, res in enumerate(results):
            print(f"[{res.status.upper()}] {res.rule_name}")
            if res.counterexample:
                print(res.counterexample)
            if res.reason:
                print(res.reason)
            if args.smt_dir:
                (smt_dir / f"case_{index + 1:02d}.smt2").write_text(res.smt2_script, encoding="utf-8")
            if index >= len(expected_statuses) or res.status != expected_statuses[index]:
                failed = True
        if failed:
            sys.exit(2)
        return

    src_path = Path(args.source)
    source_text = src_path.read_text(encoding="utf-8")
    mod_name = src_path.stem.capitalize()

    ensure_runtime_compiled(runtime_dir, args.out)
    module, sym_tables, ir_funcs, _ = compile_funny_source(
        source_text,
        mod_name,
        args.out,
        runtime_asserts=args.runtime_asserts,
        pojo_returns=args.pojo_returns,
        emit_llvm=getattr(args, "emit_llvm", False),
    )

    if getattr(args, "verify", False):
        verifier = WPVerifier()
        verified_any = False
        verification_failed = False
        smt_dir = Path(args.smt_dir) if args.smt_dir else None
        if smt_dir:
            smt_dir.mkdir(parents=True, exist_ok=True)
        for fn in module.functions:
            if not has_verification_annotations(fn):
                continue
            verified_any = True
            vc_res = verifier.verify_function(fn, sym_tables[fn.name])
            print(f"[VC {fn.name}] -> {vc_res.status}")
            if vc_res.model:
                print(vc_res.model)
            if vc_res.reason:
                print(vc_res.reason)
            if smt_dir:
                (smt_dir / f"{fn.name}.smt2").write_text(vc_res.smt2_script, encoding="utf-8")
            if vc_res.status != "unsat":
                verification_failed = True
        if not verified_any:
            print("[VC] no verification annotations found", file=sys.stderr)
            sys.exit(2)
        if verification_failed:
            sys.exit(1)

    if args.cmd == "run":
        proc = run_on_jvm(args.out, mod_name, args.func, args.args)
        if proc.stdout:
            print(proc.stdout.strip())
        if proc.returncode != 0:
            print(proc.stderr.strip(), file=sys.stderr)
            sys.exit(proc.returncode)


if __name__ == "__main__":
    main()