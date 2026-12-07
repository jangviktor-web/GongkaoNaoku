# -*- coding: utf-8 -*-
"""Pyodide 兼容补丁：补上缺失的 hashlib.pbkdf2_hmac。

Cloudflare Web Crypto 的 PBKDF2 单次迭代上限为 100000；纯 Python 20 万次
会触发 Worker CPU 超限（1101）。统一钳制到 99999 次（Web Crypto 原生、毫秒级）。
"""
import hashlib

if not hasattr(hashlib, "pbkdf2_hmac"):
    def _pbkdf2_hmac(hash_name, password, salt, iterations, dklen=None):
        import js
        from pyodide.ffi import run_sync, to_js
        if isinstance(hash_name, bytes):
            hash_name = hash_name.decode()
        if isinstance(password, str):
            password = password.encode("utf-8")
        if dklen is None:
            dklen = 32
        iterations = min(int(iterations), 99999)  # Web Crypto 硬上限
        js_hash = {"sha1": "SHA-1", "sha256": "SHA-256", "sha384": "SHA-384",
                   "sha512": "SHA-512"}.get(hash_name.lower(), hash_name.upper())

        def _u8(data):
            if isinstance(data, str):
                data = data.encode("utf-8")
            return js.Uint8Array.new(to_js(list(data)))

        key = run_sync(js.crypto.subtle.importKey(
            "raw", _u8(password), "PBKDF2", False, to_js(["deriveBits"])))
        params = to_js({"name": "PBKDF2", "salt": _u8(salt),
                        "iterations": iterations, "hash": js_hash},
                       dict_converter=js.Object.fromEntries)
        buf = run_sync(js.crypto.subtle.deriveBits(params, key, int(dklen) * 8))
        return bytes(js.Uint8Array.new(buf).to_py())

    hashlib.pbkdf2_hmac = _pbkdf2_hmac
