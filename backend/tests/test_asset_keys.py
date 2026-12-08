import unittest

from services.asset_keys import (
    MAX_DXF_BYTES,
    MAX_MODEL_BYTES,
    dxf_object_key,
    model_object_key,
    new_asset_prefix,
    sanitize_filename,
    suffix_of,
)


class AssetKeysTest(unittest.TestCase):
    def test_object_keys_are_prefixed_per_building(self) -> None:
        prefix = new_asset_prefix()
        self.assertEqual(len(prefix), 32)
        self.assertEqual(dxf_object_key(prefix), f"buildings/{prefix}/source.dxf")
        self.assertEqual(model_object_key(prefix), f"buildings/{prefix}/model.js")

    def test_new_prefix_is_unique(self) -> None:
        self.assertNotEqual(new_asset_prefix(), new_asset_prefix())

    def test_sanitize_filename_removes_path_separators(self) -> None:
        self.assertEqual(sanitize_filename("a/b\\c.dxf", "fallback.dxf"), "a_b_c.dxf")
        self.assertNotIn("/", sanitize_filename("../../etc/passwd.dxf", "fallback.dxf"))
        self.assertNotIn("\\", sanitize_filename("C:\\plans\\floor.dxf", "fallback.dxf"))

    def test_sanitize_filename_falls_back_for_empty_input(self) -> None:
        self.assertEqual(sanitize_filename("   ", "fallback.dxf"), "fallback.dxf")
        self.assertEqual(sanitize_filename(None, "fallback.dxf"), "fallback.dxf")

    def test_suffix_is_lowercase_and_extension_only(self) -> None:
        self.assertEqual(suffix_of("Plan.DXF"), ".dxf")
        self.assertEqual(suffix_of("model.js"), ".js")
        self.assertEqual(suffix_of("no-extension"), "")

    def test_size_limits(self) -> None:
        self.assertEqual(MAX_DXF_BYTES, 25 * 1024 * 1024)
        self.assertEqual(MAX_MODEL_BYTES, 50 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
