"""Static admission checks for V5 Blender scripts (no Blender dependency).

This validator must run before compilation/execution. It deliberately rejects
reflective lookup and references to dangerous functions, including aliases.
It is one layer of the runtime boundary: timeout, triangle budgets, restricted
builtins, checkpoints and path-controlled project I/O belong to the caller.
"""

import ast


SANDBOX_LIMITS = {"timeoutMs": 30_000, "maxTriangles": 2_000_000}

_ALLOWED_MODULES = frozenset({
    "bpy", "bmesh", "mathutils", "math", "random", "statistics",
    "itertools", "functools", "collections", "dsh_blender_kit",
})
_KIT_MODULES = frozenset({"geo", "character", "material", "uv", "qa", "gn", "anim", "physics", "texture", "lookdev", "mesh_asset", "human_rig_motion", "scene_spatial_ref", "cloth_collision"})
_FORBIDDEN_NAMES = frozenset({
    "exec", "eval", "compile", "__import__", "open", "input", "breakpoint",
    "globals", "locals", "vars", "getattr", "setattr", "delattr", "hasattr",
    "help", "exit", "quit",
})
_FORBIDDEN_ATTRIBUTES = frozenset({
    # Deny references as well as calls, so assignment cannot hide a capability.
    "save_as_mainfile", "save_mainfile", "open_mainfile", "quit_blender",
    "read_homefile", "read_factory_settings", "save_homefile",
    "save_userpref", "url_open", "path_open", "startfile", "execfile",
    "as_module", "script_execute", "python_file_run", "python_console",
    "run_script", "history_append", "execute", "addon_enable", "addon_install",
    "module_refresh", "driver_add", "driver_namespace", "expression",
    "handlers", "timers", "load_library",
    # Checkpoint ownership stays with the host; scripts cannot alter history.
    "undo", "redo", "undo_push", "undo_history", "undo_redo",
    "use_global_undo", "undo_steps", "undo_memory_limit",
    "register_class", "register_module", "user_resource", "resource_path",
    "f_globals", "f_locals", "f_builtins", "f_back", "f_code", "tb_frame",
    "gi_frame", "gi_code", "cr_frame", "cr_code", "ag_frame", "ag_code",
    # Low-level bpy filesystem access must use a path-controlled host op or
    # an explicitly trusted kit recipe instead of arbitrary script I/O.
    "libraries", "load", "load_from_file", "save", "save_render", "write",
    "reload", "filepath", "filepath_raw", "read", "readfile",
    "unpack", "pack_all", "script_paths", "script_path_user",
})
_ALLOWED_NODES = frozenset({
    ast.Module, ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign,
    ast.Name, ast.Load, ast.Store, ast.Del, ast.Constant, ast.Attribute,
    ast.Call, ast.keyword, ast.Import, ast.ImportFrom, ast.alias,
    ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Subscript, ast.Slice,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.For, ast.While, ast.If, ast.IfExp, ast.With, ast.withitem,
    ast.Try, ast.ExceptHandler, ast.Raise, ast.Assert, ast.Break, ast.Continue,
    ast.Pass, ast.Return, ast.FunctionDef, ast.arguments, ast.arg, ast.Lambda,
    ast.Delete, ast.Starred, ast.NamedExpr, ast.JoinedStr, ast.FormattedValue,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare,
    ast.Add, ast.Sub, ast.Mult, ast.MatMult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.Pow, ast.LShift, ast.RShift, ast.BitOr, ast.BitXor, ast.BitAnd,
    ast.Invert, ast.Not, ast.UAdd, ast.USub, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot,
    ast.In, ast.NotIn,
})


class SandboxError(ValueError):
    """A rejected script, with stable machine code and source line number."""

    def __init__(self, message, *, code="SANDBOX_VIOLATION", lineno=None):
        super().__init__(message)
        self.code = code
        self.lineno = lineno


def _private(name):
    return name.startswith("_")


def _allowed_module(name):
    if name in _ALLOWED_MODULES:
        return True
    return name in {"dsh_blender_kit." + part for part in _KIT_MODULES}


class _Checker(ast.NodeVisitor):
    def fail(self, node, message):
        raise SandboxError(message, lineno=getattr(node, "lineno", None))

    def generic_visit(self, node):
        if type(node) not in _ALLOWED_NODES:
            self.fail(node, "Unsupported syntax: " + type(node).__name__)
        super().generic_visit(node)

    def visit_Import(self, node):
        for item in node.names:
            if not _allowed_module(item.name):
                self.fail(node, "Import is not allowed: " + item.name)
            if item.asname and _private(item.asname):
                self.fail(node, "Private import aliases are not allowed")
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.level or not node.module or not _allowed_module(node.module):
            self.fail(node, "Relative or non-whitelisted import is not allowed")
        for item in node.names:
            if item.name == "*" or _private(item.name):
                self.fail(node, "Star and private imports are not allowed")
            if item.name in _FORBIDDEN_NAMES or item.name in _FORBIDDEN_ATTRIBUTES:
                self.fail(node, "Imported capability is not allowed: " + item.name)
            if item.asname and _private(item.asname):
                self.fail(node, "Private import aliases are not allowed")
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id.startswith("__") or node.id in _FORBIDDEN_NAMES:
            self.fail(node, "Name is not allowed: " + node.id)
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if _private(node.attr) or node.attr in _FORBIDDEN_ATTRIBUTES:
            self.fail(node, "Attribute is not allowed: " + node.attr)
        # wm operators can read/write files or execute external processes.
        # Import/export/render output is provided by controlled host tools.
        if node.attr == "wm" or node.attr.startswith(("import_", "export_")):
            self.fail(node, "Unrestricted Blender I/O is not allowed")
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name.startswith("__"):
            self.fail(node, "Private function names are not allowed")
        self.generic_visit(node)

    def visit_arg(self, node):
        if node.arg.startswith("__") or node.arg in _FORBIDDEN_NAMES:
            self.fail(node, "Argument name is not allowed: " + node.arg)
        self.generic_visit(node)


def check_script(code: str) -> None:
    """Return None for admitted source, otherwise raise :class:`SandboxError`.

    Imports use an exact module allowlist (plus the five public kit modules).
    Reflection helpers and private attributes are intentionally unsupported;
    this also rejects dynamically assembled ``getattr`` save/open/quit calls.
    No code is imported or executed during checking.
    """
    if not isinstance(code, str):
        raise SandboxError("Script code must be a string", code="INVALID_SCRIPT")
    try:
        tree = ast.parse(code, filename="<blender-script>", mode="exec")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise SandboxError(
            str(exc), code="INVALID_SCRIPT", lineno=getattr(exc, "lineno", None)
        ) from exc
    try:
        _Checker().visit(tree)
    except RecursionError as exc:
        raise SandboxError("Script AST is too deeply nested", code="INVALID_SCRIPT") from exc
    return None
