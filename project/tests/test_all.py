import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from funny.lexer import tokenize, LexerError
from funny.parser import Parser, ParseError
from funny.sema import SemanticAnalyzer, SemanticError
from funny.ir import IRGenerator, optimize_ir_function, lower_module, IRArrayWith
from funny.codegen_jvm import JVMCodeGenerator
from funny.codegen_llvm import LLVMCodeGenerator
from funny.vc_smt import WPVerifier
from funny.translation_validation import run_demo_validations
from funny.cli import compile_funny_source, ensure_runtime_compiled, run_on_jvm


HAS_JAVA = shutil.which("javac") is not None and shutil.which("java") is not None
HAS_SPIN = shutil.which("spin") is not None and shutil.which("gcc") is not None


class TestFunnyCompilerFull(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="funny_test_")
        self.project_root = Path(__file__).resolve().parents[1]
        self.runtime_dir = str(self.project_root / "runtime")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _compile_ir(self, src: str, mod_name: str = "TestMod", optimize: bool = True, runtime_asserts: bool = False):
        mod = Parser(tokenize(src)).parse_module(mod_name)
        sema = SemanticAnalyzer()
        syms = sema.analyze_module(mod)
        ir_funcs = lower_module(mod, syms, runtime_asserts=runtime_asserts, optimize=optimize)
        return mod, syms, sema, ir_funcs

    def test_t0_desugar_array_update(self):
        src = """
        fun upd(a: int[], i: int, v: int) returns int[] {
            b = a;
            b[i] = v;
            return b;
        }
        """
        mod = Parser(tokenize(src)).parse_module("T0Mod")
        self.assertTrue(getattr(mod.functions[0].body[1], "desugared_from_index", False))
        _, _, _, ir_funcs = self._compile_ir(src, "T0Mod")
        self.assertTrue(any(isinstance(ins, IRArrayWith) for ins in ir_funcs[0].instrs))

    def test_t0_syntax_and_lexer_errors(self):
        with self.assertRaises(LexerError):
            tokenize("fun f() returns int { return 123abc; }")
        with self.assertRaises(ParseError):
            Parser(tokenize("fun f(x: int) { return x }")).parse_module("BadSyn")

    def test_t1_semantic_errors_params_and_types(self):
        with self.assertRaises(SemanticError):
            self._compile_ir("fun f(x: int) returns int { x = 5; return x; }")
        with self.assertRaises(SemanticError):
            self._compile_ir("fun f(a: int[], i: int, v: int) returns int[] { a[i] = v; return a; }")
        with self.assertRaises(SemanticError):
            self._compile_ir("fun f() returns int { x = 1; x = true; return 0; }")

    def test_t1_negative_tuple_and_call_args(self):
        with self.assertRaises(SemanticError):
            self._compile_ir("""
            fun pair(a: int, b: int) returns (int, int) {
                return a, b;
            }
            fun caller() returns int {
                x = pair(1, 2);
                return x;
            }
            """)
        with self.assertRaises(SemanticError):
            self._compile_ir("""
            fun add(a: int, b: int) returns int {
                return a + b;
            }
            fun caller() returns int {
                return add(1, true);
            }
            """)

    def test_t1_negative_array_length_and_spec_predicates(self):
        with self.assertRaises(SemanticError):
            self._compile_ir("fun f(x: int) returns int { return x.length; }")
        with self.assertRaises(SemanticError):
            self._compile_ir("""
            fun f(x: int) returns int
                requires x + 1
            {
                return x;
            }
            """)
        with self.assertRaises(SemanticError):
            self._compile_ir("""
            fun f(x: int) returns (r: int)
                ensures unknown_var > 0
            {
                r = x;
                return r;
            }
            """)

    def test_t1_ir_optimizations(self):
        src = """
        fun opt_test(x: int) returns int {
            y = (x + 0) * 1;
            z = 2 + 3 * 4;
            return y + z;
        }
        """
        _, _, _, ir_funcs = self._compile_ir(src, "OptMod", optimize=True)
        self.assertIn("14", ir_funcs[0].format_ir())

    def test_final_class_header_and_llvm_emission(self):
        src = (self.project_root / "examples" / "sample.funny").read_text(encoding="utf-8")
        _, _, _, ir_funcs = self._compile_ir(src, "Sample")
        arts = JVMCodeGenerator("Sample").compile_module(ir_funcs)
        self.assertTrue(arts.main_class_bytes.startswith(b"\xca\xfe\xba\xbe"))
        llvm_code = LLVMCodeGenerator("Sample").generate_module(ir_funcs)
        self.assertIn("define i32 @fib(i32 %arg_n)", llvm_code)

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_final_jvm_execution_fib_divmod_update_and_while(self):
        src = """
        fun fib(n: int) returns int {
            if (n <= 1) {
                return n;
            }
            return fib(n - 1) + fib(n - 2);
        }

        fun divmod(a: int, b: int) returns (q: int, r: int) {
            return a / b, a % b;
        }

        fun update_copy(a: int[], idx: int, val: int) returns (int, int) {
            b = a;
            b[idx] = val;
            return a[idx], b[idx];
        }

        fun sum_to(n: int) returns int {
            i = 1;
            acc = 0;
            while (i <= n)
                invariant i >= 1 && acc >= 0
            {
                acc = acc + i;
                i = i + 1;
            }
            return acc;
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)
        compile_funny_source(src, "Sample", self.tmpdir)

        p_fib = run_on_jvm(self.tmpdir, "Sample", "fib", ["10"])
        self.assertEqual(p_fib.returncode, 0, p_fib.stderr)
        self.assertEqual(p_fib.stdout.strip(), "55")

        p_dm = run_on_jvm(self.tmpdir, "Sample", "divmod", ["17", "5"])
        self.assertEqual(p_dm.returncode, 0, p_dm.stderr)
        self.assertEqual(p_dm.stdout.strip(), "[3, 2]")

        p_upd = run_on_jvm(self.tmpdir, "Sample", "update_copy", ["[10, 20, 30]", "1", "99"])
        self.assertEqual(p_upd.returncode, 0, p_upd.stderr)
        self.assertEqual(p_upd.stdout.strip(), "[20, 99]")

        p_sum = run_on_jvm(self.tmpdir, "Sample", "sum_to", ["5"])
        self.assertEqual(p_sum.returncode, 0, p_sum.stderr)
        self.assertEqual(p_sum.stdout.strip(), "15")

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_final_jvm_array_length_and_chained_calls(self):
        src = """
        fun arr_len(a: int[]) returns int {
            return a.length;
        }

        fun swap_pair(x: int, y: int) returns (int, int) {
            return y, x;
        }

        fun swap_twice(x: int, y: int) returns (int, int) {
            a, b = swap_pair(x, y);
            return swap_pair(a, b);
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)
        compile_funny_source(src, "ArrChainMod", self.tmpdir)

        p_len = run_on_jvm(self.tmpdir, "ArrChainMod", "arr_len", ["[4, 8, 15, 16, 23]"])
        self.assertEqual(p_len.returncode, 0, p_len.stderr)
        self.assertEqual(p_len.stdout.strip(), "5")

        p_sw = run_on_jvm(self.tmpdir, "ArrChainMod", "swap_twice", ["7", "13"])
        self.assertEqual(p_sw.returncode, 0, p_sw.stderr)
        self.assertEqual(p_sw.stdout.strip(), "[7, 13]")

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_final_jvm_div_by_zero_and_out_of_bounds(self):
        src = """
        fun divmod(a: int, b: int) returns (q: int, r: int) {
            return a / b, a % b;
        }

        fun read_at(a: int[], idx: int) returns int {
            return a[idx];
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)
        compile_funny_source(src, "ExcMod", self.tmpdir)

        p_div0 = run_on_jvm(self.tmpdir, "ExcMod", "divmod", ["10", "0"])
        self.assertNotEqual(p_div0.returncode, 0)
        self.assertIn("ArithmeticException", p_div0.stderr)

        p_oob = run_on_jvm(self.tmpdir, "ExcMod", "read_at", ["[1, 2]", "5"])
        self.assertNotEqual(p_oob.returncode, 0)
        self.assertIn("ArrayIndexOutOfBoundsException", p_oob.stderr)

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_bonus_pojo_returns_bool_and_array_type(self):
        src = """
        fun pair(a: int, b: int) returns (int, int) {
            return a + 1, b + 2;
        }

        fun use_pair(x: int) returns int {
            u, v = pair(x, x * 2);
            return u + v;
        }

        fun pick_flag(flag: bool, arr: array<int>) returns int {
            if (flag) {
                return arr[0];
            }
            return arr[1];
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)
        compile_funny_source(src, "BonusMod", self.tmpdir, pojo_returns=True)
        self.assertTrue(os.path.exists(os.path.join(self.tmpdir, "BonusMod$Tuple_pair.class")))

        p_pair = run_on_jvm(self.tmpdir, "BonusMod", "use_pair", ["3"])
        self.assertEqual(p_pair.returncode, 0, p_pair.stderr)
        self.assertEqual(p_pair.stdout.strip(), "12")

        p_true = run_on_jvm(self.tmpdir, "BonusMod", "pick_flag", ["true", "[42, 99]"])
        self.assertEqual(p_true.returncode, 0, p_true.stderr)
        self.assertEqual(p_true.stdout.strip(), "42")

        p_false = run_on_jvm(self.tmpdir, "BonusMod", "pick_flag", ["false", "[42, 99]"])
        self.assertEqual(p_false.returncode, 0, p_false.stderr)
        self.assertEqual(p_false.stdout.strip(), "99")

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_bonus_runtime_asserts_flag_on_and_off(self):
        src = """
        fun check_pos(x: int) returns int {
            assume x != -999;
            assert x > 0;
            return x;
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)

        compile_funny_source(src, "AssertOff", self.tmpdir, runtime_asserts=False)
        p_off = run_on_jvm(self.tmpdir, "AssertOff", "check_pos", ["-1"])
        self.assertEqual(p_off.returncode, 0, p_off.stderr)
        self.assertEqual(p_off.stdout.strip(), "-1")

        compile_funny_source(src, "AssertOn", self.tmpdir, runtime_asserts=True)
        p_on_fail = run_on_jvm(self.tmpdir, "AssertOn", "check_pos", ["-1"])
        self.assertNotEqual(p_on_fail.returncode, 0)
        self.assertIn("AssertionError", p_on_fail.stderr)

    def test_bonus_wp_z3_and_translation_validation(self):
        valid_cases = [
            """
            fun inc_pos(x: int) returns (r: int)
                requires x >= 0
                ensures r > 0
            {
                r = x + 1;
                return r;
            }
            """,
            """
            fun abs_val(x: int) returns (r: int)
                ensures r >= 0
            {
                if (x >= 0) {
                    r = x;
                } else {
                    r = -x;
                }
                return r;
            }
            """,
            """
            fun keep_same(x: int) returns (r: int)
                ensures r == old(x)
            {
                r = x;
                return r;
            }
            """,
        ]
        invalid_cases = [
            """
            fun bad_post(x: int) returns (r: int)
                requires x > 0
                ensures r < 0
            {
                r = x + 1;
                return r;
            }
            """,
            """
            fun bad_assert(x: int) returns int {
                assert x > 10;
                return x;
            }
            """,
            """
            fun bad_old(x: int) returns (r: int)
                ensures r == old(x)
            {
                r = x + 1;
                return r;
            }
            """,
        ]

        verifier = WPVerifier()
        for idx, src in enumerate(valid_cases):
            mod, syms, _, _ = self._compile_ir(src, f"VcValid{idx}")
            fn = mod.functions[0]
            res = verifier.verify_function(fn, syms[fn.name])
            if res.status == "z3_missing":
                break
            self.assertEqual(res.status, "unsat")

        for idx, src in enumerate(invalid_cases):
            mod, syms, _, _ = self._compile_ir(src, f"VcInvalid{idx}")
            fn = mod.functions[0]
            res = verifier.verify_function(fn, syms[fn.name])
            if res.status == "z3_missing":
                break
            self.assertEqual(res.status, "sat")
            self.assertIsNotNone(res.model)

        tv_results = run_demo_validations()
        self.assertEqual(len(tv_results), 3)
        if tv_results[0].status != "z3_missing":
            self.assertEqual(tv_results[0].status, "unsat")
            self.assertEqual(tv_results[1].status, "unsat")
            self.assertEqual(tv_results[2].status, "sat")

    @unittest.skipUnless(HAS_SPIN, "spin/gcc not installed")
    def test_bonus_spin_frame_stack_model(self):
        spin_dir = self.project_root / "models" / "spin"
        script = spin_dir / "run_spin.sh"
        model = spin_dir / "frame_stack.pml"
        self.assertTrue(model.exists())
        if script.exists():
            proc = subprocess.run(["bash", str(script)], cwd=str(spin_dir), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_step01_to_step14_and_sample_examples(self):
        examples_dir = self.project_root / "examples"
        self.assertTrue(examples_dir.exists(), f"Examples directory not found: {examples_dir}")

        target_files = []
        sample_file = examples_dir / "sample.funny"
        if sample_file.exists():
            target_files.append(sample_file)

        for step_idx in range(1, 15):
            step_dir = examples_dir / f"step{step_idx:02d}"
            if step_dir.exists():
                target_files.extend(sorted(step_dir.glob("*.funny")))

        self.assertGreaterEqual(
            len(target_files),
            43,
            f"Expected at least 43 .funny files in sample.funny and step01-step14, found {len(target_files)}",
        )

        for path in target_files:
            rel_path = path.relative_to(self.project_root)
            with self.subTest(file=str(rel_path)):
                source = path.read_text(encoding="utf-8")
                is_bad = path.stem.startswith("bad_")
                mod_name = "".join(part.capitalize() for part in path.stem.split("_")) or "FunnyModule"

                if is_bad:
                    with self.assertRaises(
                        (LexerError, ParseError, SemanticError),
                        msg=f"Expected compilation error for negative test {rel_path}",
                    ):
                        self._compile_ir(source, mod_name, optimize=True)
                else:
                    _, _, _, ir_funcs = self._compile_ir(source, mod_name, optimize=True)
                    arts = JVMCodeGenerator(mod_name).compile_module(ir_funcs)
                    self.assertTrue(arts.main_class_bytes.startswith(b"\xca\xfe\xba\xbe"))


if __name__ == "__main__":
    unittest.main()
