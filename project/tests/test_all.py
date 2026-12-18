import json
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from funny.ast_nodes import TYPE_BOOL, TYPE_INT
from funny.lexer import tokenize, LexerError
from funny.parser import Parser, ParseError
from funny.sema import SemanticAnalyzer, SemanticError
from funny.ir import ConstOp, IRBinOp, IRGenerator, optimize_ir_function, lower_module, IRArrayWith, IRCopy, VarOp
from funny.codegen_jvm import JVMCodeGenerator
from funny.codegen_llvm import LLVMCodeGenerator
from funny.vc_smt import WPVerifier
from funny.translation_validation import run_demo_validations, validate_block_transformation
from funny.cli import compile_funny_source, ensure_runtime_compiled, run_on_jvm
from golden_support import golden_snapshot, GOLDEN_DIR, GOLDEN_SOURCE_PATH


HAS_JAVA = shutil.which("javac") is not None and shutil.which("java") is not None
HAS_SPIN = shutil.which("spin") is not None and shutil.which("gcc") is not None
HAS_CLANG = shutil.which("clang") is not None
HAS_Z3 = shutil.which("z3") is not None or importlib.util.find_spec("z3") is not None
HAS_Z3_CLI = shutil.which("z3") is not None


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

    def test_t0_golden_tokens_ast_and_desugaring(self):
        expected = json.loads((GOLDEN_DIR / "t0_snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(golden_snapshot(), expected)

        source = GOLDEN_SOURCE_PATH.read_text(encoding="utf-8")
        module = Parser(tokenize(source)).parse_module("GoldenT0")
        update = module.functions[0].body[1]
        self.assertTrue(update.desugared_from_index)
        _, _, _, ir_funcs = self._compile_ir(source, "GoldenT0")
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
        with self.assertRaisesRegex(SemanticError, "read-only parameter 'n'"):
            self._compile_ir("fun f(n: int) returns int { while (n > 0) { n = n - 1; } return n; }")
        with self.assertRaises(SemanticError):
            self._compile_ir("fun f() returns int { x = 1; x = true; return 0; }")

    def test_t1_int_literal_signed_32_bit_range(self):
        self._compile_ir("fun min_value() returns int { return -2147483648; }")
        with self.assertRaisesRegex(SemanticError, "signed 32-bit range"):
            self._compile_ir("fun too_large() returns int { return 2147483648; }")
        with self.assertRaisesRegex(SemanticError, "signed 32-bit range"):
            self._compile_ir("fun too_small() returns int { return -2147483649; }")
        with self.assertRaisesRegex(SemanticError, "array<int>"):
            self._compile_ir("fun bad_array(a: array<bool>) returns bool { return true; }")

    def test_mandatory_multi_return_abi_is_int_array(self):
        self.assertEqual(JVMCodeGenerator("Abi")._return_descriptor("pair", [TYPE_INT, TYPE_BOOL]), "[I")
        _, _, _, ir_funcs = self._compile_ir(
            "fun mixed(a: int[]) returns (items: int[], count: int) { return a, 1; }",
            "MixedTuple",
        )
        with self.assertRaisesRegex(ValueError, "default multi-return ABI"):
            JVMCodeGenerator("MixedTuple").compile_module(ir_funcs)
        pojo_artifacts = JVMCodeGenerator("MixedTuple", use_pojo_returns=True).compile_module(ir_funcs)
        self.assertIn("MixedTuple$Tuple_mixed", pojo_artifacts.extra_classes)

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
    def test_final_jvm_int32_wraparound_and_min_literal(self):
        source = """
        fun add_overflow() returns int { return 2147483647 + 1; }
        fun negate_min() returns int { return -(-2147483648); }
        fun div_overflow() returns int { return -2147483648 / -1; }
        fun rem_overflow() returns int { return -2147483648 % -1; }
        """
        module = Parser(tokenize(source)).parse_module("Overflow")
        symbols = SemanticAnalyzer().analyze_module(module)
        expected = {
            "add_overflow": "-2147483648",
            "negate_min": "-2147483648",
            "div_overflow": "-2147483648",
            "rem_overflow": "0",
        }

        for optimized in (False, True):
            output_dir = Path(self.tmpdir) / ("optimized" if optimized else "unoptimized")
            output_dir.mkdir()
            ir_funcs = lower_module(module, symbols, optimize=optimized)
            artifacts = JVMCodeGenerator("Overflow").compile_module(ir_funcs)
            (output_dir / "Overflow.class").write_bytes(artifacts.main_class_bytes)
            ensure_runtime_compiled(self.runtime_dir, str(output_dir))
            for function, expected_value in expected.items():
                result = run_on_jvm(str(output_dir), "Overflow", function, [])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected_value)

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
    def test_bonus_pojo_returns_mixed_three_value_tuple(self):
        src = """
        fun make(a: int[], flag: bool) returns (items: int[], ok: bool, count: int) {
            return a, flag, a.length;
        }

        fun use(a: int[], flag: bool) returns int {
            items, ok, count = make(a, flag);
            if (ok) {
                return items[0] + count;
            }
            return 0;
        }
        """
        ensure_runtime_compiled(self.runtime_dir, self.tmpdir)
        compile_funny_source(src, "MixedPojo", self.tmpdir, pojo_returns=True)
        self.assertTrue(os.path.exists(os.path.join(self.tmpdir, "MixedPojo$Tuple_make.class")))
        result = run_on_jvm(self.tmpdir, "MixedPojo", "use", ["[7, 9]", "true"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "9")

    @unittest.skipUnless(HAS_JAVA, "javac/java not installed")
    def test_bonus_runtime_asserts_flag_on_and_off(self):
        src = """
        fun check_pos(x: int) returns int {
            assume x != -999;
            assert x > 0;
            return x;
        }

        fun check_assumption(x: int) returns int {
            assume x != 0;
            return x;
        }

        fun check_precondition(x: int) requires x > 0 returns int {
            return x;
        }

        fun check_postcondition(x: int) returns (r: int) ensures r > 0 {
            r = x;
            return r;
        }

        fun check_invariant(n: int) returns int {
            i = 0;
            while (i < n) invariant i > 0 {
                i = i + 1;
            }
            return i;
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

        p_assume_off = run_on_jvm(self.tmpdir, "AssertOff", "check_assumption", ["0"])
        self.assertEqual(p_assume_off.returncode, 0, p_assume_off.stderr)
        self.assertEqual(p_assume_off.stdout.strip(), "0")
        p_assume_on = run_on_jvm(self.tmpdir, "AssertOn", "check_assumption", ["0"])
        self.assertNotEqual(p_assume_on.returncode, 0)
        self.assertIn("AssertionError", p_assume_on.stderr)

        for function, args in (
            ("check_precondition", ["0"]),
            ("check_postcondition", ["-1"]),
            ("check_invariant", ["1"]),
        ):
            with self.subTest(function=function):
                failure = run_on_jvm(self.tmpdir, "AssertOn", function, args)
                self.assertNotEqual(failure.returncode, 0)
                self.assertIn("AssertionError", failure.stderr)

    def test_bonus_wp_models_jvm_ints_arrays_and_unsupported_loops(self):
        wrap_src = """
        fun wrap(x: int) returns (r: int)
            requires x == 2147483647
            ensures r < 0
        {
            r = x + 1;
            return r;
        }
        """
        module, symbols, _, _ = self._compile_ir(wrap_src, "VcWrap")
        result = WPVerifier().verify_function(module.functions[0], symbols["wrap"])
        self.assertEqual(result.status, "unsat", result.model)

        array_src = """
        fun keep_length(a: int[], i: int, v: int) returns (r: int[])
            requires i >= 0 && i < a.length
            ensures r.length == old(a).length
        {
            r = a;
            r[i] = v;
            return r;
        }
        """
        module, symbols, _, _ = self._compile_ir(array_src, "VcArray")
        result = WPVerifier().verify_function(module.functions[0], symbols["keep_length"])
        self.assertEqual(result.status, "unsat", result.model)

        no_invariant_src = """
        fun no_invariant() returns (r: int)
            ensures false
        {
            i = 0;
            while (i < 1) { i = i + 1; }
            r = i;
            return r;
        }
        """
        module, symbols, _, _ = self._compile_ir(no_invariant_src, "VcNoInvariant")
        result = WPVerifier().verify_function(module.functions[0], symbols["no_invariant"])
        self.assertEqual(result.status, "unknown")
        self.assertIn("invariant", result.reason.lower())

    def test_bonus_wp_z3_and_translation_validation(self):
        valid_cases = [
            """
            fun inc_pos(x: int) returns (r: int)
                requires x >= 0 && x < 2147483647
                ensures r > 0
            {
                r = x + 1;
                return r;
            }
            """,
            """
            fun abs_val(x: int) returns (r: int)
                requires x != -2147483648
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
            self.assertEqual(res.status, "unsat", f"valid case {idx}: {res.model or res.reason}")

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
            self.assertIn("QF_BV", tv_results[0].smt2_script)

        division = validate_block_transformation(
            "division is not modeled", [IRBinOp("res", "/", VarOp("x"), ConstOp(1))],
            [IRBinOp("res", "/", VarOp("x"), ConstOp(1))], ["res"],
        )
        self.assertEqual(division.status, "unsupported")
        if HAS_Z3:
            missing_liveout = validate_block_transformation(
                "removed live output", [IRCopy("res", ConstOp(1))], [], ["res"]
            )
            self.assertEqual(missing_liveout.status, "sat")

        if HAS_Z3:
            env = os.environ.copy()
            env["PYTHONPATH"] = str(self.project_root / "src")
            smt_dir = Path(self.tmpdir) / "tv_smt"
            tv_cli = subprocess.run(
                [sys.executable, "-m", "funny.cli", "tv-demo", "--smt-dir", str(smt_dir)],
                cwd=str(self.project_root),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(tv_cli.returncode, 0, tv_cli.stderr)
            self.assertIn("[SAT] Buggy rule", tv_cli.stdout)
            self.assertEqual(len(list(smt_dir.glob("*.smt2"))), 3)
            tv_script = (smt_dir / "case_01.smt2").read_text(encoding="utf-8")
            self.assertIn("QF_BV", tv_script)
            self.assertNotIn("(get-model)", tv_script)

    @unittest.skipUnless(HAS_Z3, "Z3 not installed")
    def test_bonus_batch_contract_verifier(self):
        script = self.project_root / "scripts" / "verify_contracts.py"
        smt_dir = Path(self.tmpdir) / "batch_smt"
        proc = subprocess.run(
            [sys.executable, str(script), "--smt-dir", str(smt_dir)],
            cwd=str(self.project_root),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Verified 3/3 expected cases", proc.stdout)
        self.assertEqual(len(list(smt_dir.rglob("*.smt2"))), 3)
        unsat_script = smt_dir / "examples" / "bonus" / "vc_wraparound_wraparound.smt2"
        sat_script = smt_dir / "examples" / "bonus" / "vc_counterexample_broken_postcondition.smt2"
        for script in (unsat_script, sat_script):
            self.assertTrue(script.exists())
            self.assertNotIn("(get-model)", script.read_text(encoding="utf-8"))
        if HAS_Z3_CLI:
            for script, expected in ((unsat_script, "unsat"), (sat_script, "sat")):
                result = subprocess.run(["z3", str(script)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip().splitlines()[0], expected)

    @unittest.skipUnless(HAS_JAVA and HAS_Z3, "javac/java and Z3 are required")
    def test_bonus_cli_verify_selects_nested_loop_invariant(self):
        source = self.project_root / "examples" / "bonus" / "vc_loop_invariant.funny"
        smt_dir = Path(self.tmpdir) / "cli_smt"
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.project_root / "src")
        proc = subprocess.run(
            [sys.executable, "-m", "funny.cli", "compile", str(source), "--verify", "--smt-dir", str(smt_dir), "-o", self.tmpdir],
            cwd=str(self.project_root),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("[VC count_to] -> unsat", proc.stdout)
        vc_file = smt_dir / "count_to.smt2"
        self.assertTrue(vc_file.exists())
        vc_text = vc_file.read_text(encoding="utf-8")
        self.assertIn("BitVec 32", vc_text)
        self.assertNotIn("(get-model)", vc_text)

    @unittest.skipUnless(HAS_SPIN, "spin/gcc not installed")
    def test_bonus_spin_frame_stack_model(self):
        spin_dir = self.project_root / "models" / "spin"
        script = spin_dir / "run_spin.sh"
        model = spin_dir / "frame_stack.pml"
        self.assertTrue(model.exists())
        if script.exists():
            proc = subprocess.run(["bash", str(script)], cwd=str(spin_dir), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertGreaterEqual(proc.stdout.count("errors: 0"), 3, proc.stdout)
            self.assertIn("errors: 1", proc.stdout)
            trail_output = proc.stdout.split("--- Контрпример (trail) ---", 1)[1]
            self.assertIn("depth>=1", trail_output)
            self.assertNotIn("depth>=3", trail_output)
            self.assertIn("overflow_err = 1", trail_output)

    @unittest.skipUnless(HAS_CLANG, "clang not installed")
    def test_bonus_llvm_executes_arithmetic_branches_loops_and_arrays(self):
        src = """
        fun sum_to(n: int) returns int {
            i = 0;
            total = 0;
            while (i < n) {
                total = total + i;
                i = i + 1;
            }
            return total;
        }

        fun choose(flag: bool, x: int, y: int) returns int {
            if (flag) { return x; }
            return y;
        }

        fun is_positive(x: int) returns bool {
            return x > 0;
        }

        fun divide(x: int, y: int) returns int {
            return x / y;
        }

        fun remainder(x: int, y: int) returns int {
            return x % y;
        }

        fun update(a: int[], i: int, v: int) returns int[] {
            b = a;
            b[i] = v;
            return b;
        }
        """
        _, _, _, ir_funcs = self._compile_ir(src, "LLVMCheck")
        llvm_code = LLVMCodeGenerator("LLVMCheck").generate_module(ir_funcs)
        runtime_src = self.project_root / "runtime" / "llvm" / "funny_runtime.c"
        harness = """
        #include <stdint.h>
        #include <stdarg.h>
        typedef struct FunnyArray FunnyArray;
        int32_t sum_to(int32_t);
        int32_t choose(_Bool, int32_t, int32_t);
        _Bool is_positive(int32_t);
        int32_t divide(int32_t, int32_t);
        int32_t remainder(int32_t, int32_t);
        FunnyArray *update(FunnyArray *, int32_t, int32_t);
        FunnyArray *funny_array_of(int32_t, ...);
        int32_t funny_array_get(FunnyArray *, int32_t);
        int main(void) {
            FunnyArray *input = funny_array_of(2, 4, 9);
            FunnyArray *output = update(input, 1, 12);
            return !(sum_to(10) == 45 && choose(1, 7, 8) == 7 &&
                     is_positive(1) && divide((-2147483647 - 1), -1) == (-2147483647 - 1) &&
                     remainder((-2147483647 - 1), -1) == 0 &&
                     funny_array_get(input, 1) == 9 && funny_array_get(output, 1) == 12);
        }
        """
        ll_path = Path(self.tmpdir) / "LLVMCheck.ll"
        harness_path = Path(self.tmpdir) / "llvm_harness.c"
        executable = Path(self.tmpdir) / "llvm_harness"
        ll_path.write_text(llvm_code, encoding="utf-8")
        harness_path.write_text(harness, encoding="utf-8")
        compile_result = subprocess.run(
            ["clang", str(ll_path), str(runtime_src), str(harness_path), "-o", str(executable)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(compile_result.returncode, 0, compile_result.stderr)
        execution = subprocess.run([str(executable)], capture_output=True, text=True)
        self.assertEqual(execution.returncode, 0, execution.stderr)

    @unittest.skipUnless(HAS_JAVA and HAS_CLANG, "javac/java and clang are required")
    def test_bonus_llvm_runner_matches_jvm_for_int_and_bool(self):
        script = self.project_root / "scripts" / "run_llvm_example.py"
        source = self.project_root / "examples" / "bonus" / "llvm_arithmetic.funny"
        for function, args, expected in (
            ("sum_to", ["10"], "45"),
            ("is_positive", ["10"], "true"),
        ):
            with self.subTest(function=function):
                proc = subprocess.run(
                    [sys.executable, str(script), str(source), "--func", function, "--args", *args],
                    cwd=str(self.project_root),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                self.assertIn(f"JVM:   {expected}", proc.stdout)
                self.assertIn(f"LLVM:  {expected}", proc.stdout)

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
