import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.data_engine.recipes import export_recipe
from app.main import app


class TestRecipes(unittest.TestCase):
    def setUp(self):
        # Recipe integration tests deliberately exceed the interactive request budget.
        # Throttling itself is covered separately in test_api.
        budget = patch("app.config.RATE_LIMIT_REQUESTS", 10000)
        budget.start()
        self.addCleanup(budget.stop)
        self.client = TestClient(app)

    def upload(self, data):
        response = self.client.post("/api/datasets", files={"file": ("data.csv", data, "text/csv")})
        self.assertEqual(response.status_code, 200, response.text)
        snap = response.json()
        return "/api/datasets/" + snap["dataset"]["id"], snap["revision"]

    def save(self, data, *actions):
        path, revision = self.upload(data)
        for action in actions:
            response = self.client.post(path + "/clean", json=action)
            self.assertEqual(response.status_code, 200, response.text)
            revision = response.json()["revision"]
        response = self.client.get(path + "/recipe", params={"expected_revision": revision})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["content"]

    def test_preview_measures_final_table_after_conversion_fill_and_removals(self):
        data = b"id,amount,notes\na,bad,\na,3,ok\nb,7,\n"
        content = self.save(data, dict(action="convert_numeric", column="amount"),
                            dict(action="fill_missing_numeric", column="amount", value="median"),
                            dict(action="drop_duplicates", columns=["id"], keep="first"),
                            dict(action="drop_column", column="notes"))
        path, revision = self.upload(data)
        payload = dict(content=content, expected_revision=revision)
        preview = self.client.post(path + "/recipe/preview", json=payload).json()
        self.assertEqual(preview["reviews"][0]["new_blanks"], 1)
        self.assertEqual(preview["before"], dict(rows=3, columns=3, blanks=2))
        self.assertEqual(preview["after"], dict(rows=2, columns=2, blanks=0))
        self.assertEqual(self.client.get(path).json()["revision"], revision)
        response = self.client.post(path + "/recipe/apply", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get(path + "/rows").json()["rows"],
                         [dict(id="a", amount=5), dict(id="b", amount=7)])

    def test_frozen_median_rename_and_key_order(self):
        content = self.save(b"id,n\na,2\nb,6\na,\n",
                            dict(action="rename_column", column="n", value="amount"),
                            dict(action="fill_missing_numeric", column="amount", value="median"),
                            dict(action="drop_duplicates", columns=["id"], keep="last"))
        self.assertNotIn("revision", content)
        self.assertNotIn("examples", content)
        path, revision = self.upload(b"extra,n,id\nx,100,a\ny,200,b\nz,,a\n")
        payload = dict(content=content, expected_revision=revision)
        preview = self.client.post(path + "/recipe/preview", json=payload).json()
        self.assertEqual(preview["reviews"][2]["rows_removed"], 1)
        self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 0)
        self.assertEqual(self.client.post(path + "/recipe/apply", json=payload).status_code, 200)
        self.assertEqual(self.client.get(path + "/rows").json()["rows"],
                         [dict(extra="y", amount=200, id="b"), dict(extra="z", amount=4, id="a")])
        self.assertEqual(self.client.post(path + "/recipe/apply", json=payload).status_code, 409)
        self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 3)
        self.client.post(path + "/clean/undo")
        self.assertEqual(len(self.client.get(path + "/rows").json()["rows"]), 3)

    def test_later_step_failure_and_storage_error_are_atomic(self):
        content = self.save(b"k,n\na,2\nb,\n", dict(action="lowercase_column", column="k"),
                            dict(action="fill_missing_numeric", column="n", value="mean"))
        for data in [b"k,n\nA,str\nB,word\n", b"k,other\nA,1\nB,2\n"]:
            path, revision = self.upload(data)
            for endpoint in ("preview", "apply"):
                response = self.client.post(path + "/recipe/" + endpoint,
                                            json=dict(content=content, expected_revision=revision))
                self.assertEqual(response.status_code, 400)
                self.assertIn("Step 2", response.text)
                self.assertEqual(self.client.get(path).json()["revision"], revision)
                self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 0)
        path, revision = self.upload(b"k,n\nA,9\nB,\n")
        with patch("app.main.store._persist", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.client.post(path + "/recipe/apply", json=dict(content=content, expected_revision=revision))
        self.assertEqual(self.client.get(path).json()["revision"], revision)
        self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 0)

    def test_invalid_documents_and_legacy_history(self):
        with self.assertRaisesRegex(ValueError, "Step 1"):
            export_recipe([{"transformation": None}])
        content = self.save(b"name,n\na,2\nb,3\n", dict(action="trim_whitespace", column="name"))
        path, revision = self.upload(b"name,n\na,2\nb,3\n")
        step = json.loads(content)["steps"][0]
        for change in [dict(operation_version=2), dict(requires={}), dict(operation="eval"),
                       dict(parameters={"column": "name", "extra": True}), dict(script="x")]:
            bad = json.dumps(dict(schema_version=1, steps=[{**step, **change}]))
            response = self.client.post(path + "/recipe/apply", json=dict(content=bad, expected_revision=revision))
            self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 0)

    def test_constant_removal_preserves_new_matches_and_round_trips(self):
        content = self.save(b"id,a,b\n1,x,y\n2,x,y\n", dict(action="drop_constant_columns"))
        path, revision = self.upload(b"b,new,id,a\nz,same,1,q\nz,same,2,q\n")
        payload = dict(content=content, expected_revision=revision)
        before = self.client.get(path + "/rows").json()["rows"]
        preview = self.client.post(path + "/recipe/preview", json=payload).json()
        self.assertCountEqual(preview["reviews"][0]["columns_removed"], ["a", "b"])
        result = self.client.post(path + "/recipe/apply", json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.client.get(path + "/rows").json()["rows"],
                         [{"id": 1, "new": "same"}, {"id": 2, "new": "same"}])
        current = self.client.get(path).json()["revision"]
        saved = self.client.get(path + "/recipe", params={"expected_revision": current}).json()
        step = json.loads(saved["content"])["steps"][0]
        self.assertCountEqual(step["parameters"]["columns"], ["a", "b"])
        self.client.post(path + "/clean/undo")
        self.assertEqual(self.client.get(path + "/rows").json()["rows"], before)

    def test_sparse_removal_at_threshold_and_failed_replay(self):
        def data(filled):
            return ("id,note\n" + "".join(f"{i},{'x' if i < filled else ''}\n" for i in range(10))).encode()

        content = self.save(data(1), dict(action="rename_column", column="id", value="key"),
                            dict(action="drop_empty_columns"))
        path, revision = self.upload(data(2))
        for endpoint in ("preview", "apply"):
            response = self.client.post(path + "/recipe/" + endpoint,
                                        json=dict(content=content, expected_revision=revision))
            self.assertEqual(response.status_code, 400)
            self.assertIn("Step 2", response.text)
            self.assertIn("90%", response.text)
            self.assertEqual(self.client.get(path).json()["revision"], revision)
            self.assertEqual(self.client.get(path + "/cleaning").json()["length"], 0)

    def test_unscoped_or_changed_constant_removal_is_rejected(self):
        content = self.save(b"id,a\n1,x\n2,x\n", dict(action="drop_constant_columns"))
        path, revision = self.upload(b"id,a\n1,x\n2,y\n")
        recipe = json.loads(content)
        for columns in (["a"], None, [], ["a", "a"], ["id"]):
            recipe["steps"][0]["parameters"]["columns"] = columns
            result = self.client.post(path + "/recipe/apply",
                                      json=dict(content=json.dumps(recipe), expected_revision=revision))
            self.assertEqual(result.status_code, 400, result.text)
            self.assertEqual(self.client.get(path).json()["revision"], revision)

    def test_bulk_fill_only_targets_fitted_columns(self):
        content = self.save(b"a,b,c\n2,,4\n,10,4\n6,20,5\n", dict(action="fill_all_numeric_median"))
        self.assertEqual(len(json.loads(content)["steps"]), 2)
        path, revision = self.upload(b"a,b,c\n,,\n100,200,1\n,,3\n")
        response = self.client.post(path + "/recipe/apply", json=dict(content=content, expected_revision=revision))
        self.assertEqual(response.status_code, 200, response.text)
        rows = self.client.get(path + "/rows").json()["rows"]
        self.assertEqual(rows[-1], {"a": 4, "b": 15, "c": 3})

    def test_reject_malformed_or_oversized_recipe(self):
        path, revision = self.upload(b"x,y\n1,2\n3,4\n")
        for content in ("{", '{"schema_version":2,"steps":[]}', " " * (1024 * 1024 + 1)):
            result = self.client.post(path + "/recipe/preview", json=dict(content=content, expected_revision=revision))
            self.assertEqual(result.status_code, 400)

    def test_conversion_warning_and_whole_table_guard(self):
        source = b"n,other\nbad,a\n3,b\n"
        content = self.save(source, dict(action="convert_numeric", column="n"))
        path, revision = self.upload(b"n,other,extra\n4,a,x\nbad,b,y\n")
        url = path + "/recipe/preview"
        result = self.client.post(url, json=dict(content=content, expected_revision=revision))
        self.assertEqual(result.json()["reviews"][0]["new_blanks"], 1)
        content = self.save(source, dict(action="drop_duplicates"))
        result = self.client.post(url, json=dict(content=content, expected_revision=revision))
        self.assertEqual(result.status_code, 400)
        self.assertIn("whole-table", result.text)

    def test_explicit_dates_preview_replay_and_undo(self):
        for date_format, expected in [("%d/%m/%Y", "2026-02-01"), ("%m/%d/%Y", "2026-01-02")]:
            with self.subTest(date_format=date_format):
                content = self.save(b"day,id\n01/02/2026,a\n29/02/2024,b\n",
                                    dict(action="standardize_dates", column="day", date_format=date_format))
                step = json.loads(content)["steps"][0]
                self.assertEqual(step["parameters"]["date_format"], date_format)
                path, revision = self.upload(b"id,day\na,01/02/2026\nb,31/02/2026\nc,\n")
                payload = dict(content=content, expected_revision=revision)
                before = self.client.get(path + "/rows").json()["rows"]
                review = self.client.post(path + "/recipe/preview", json=payload)
                self.assertEqual(review.status_code, 200, review.text)
                self.assertEqual(review.json()["reviews"][0]["new_blanks"], 1)
                self.assertEqual(self.client.get(path + "/rows").json()["rows"], before)
                response = self.client.post(path + "/recipe/apply", json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                rows = self.client.get(path + "/rows").json()["rows"]
                self.assertTrue(rows[0]["day"].startswith(expected), rows)
                self.assertIsNone(rows[1]["day"])
                self.assertIsNone(rows[2]["day"])
                self.client.post(path + "/clean/undo")
                self.assertEqual(self.client.get(path + "/rows").json()["rows"], before)

    def test_automatic_and_unknown_date_formats_cannot_be_replayed(self):
        path, revision = self.upload(b"day,id\n2026-01-02,a\nbad,b\n")
        for date_format in ("mixed", "%y-%m-%d", ""):
            result = self.client.post(path + "/clean/preview",
                                      json=dict(action="standardize_dates", column="day", date_format=date_format))
            self.assertEqual(result.status_code, 400)
            self.assertEqual(self.client.get(path).json()["revision"], revision)
        response = self.client.post(path + "/clean", json=dict(action="standardize_dates", column="day"))
        self.assertEqual(response.status_code, 200, response.text)
        revision = response.json()["revision"]
        result = self.client.get(path + "/recipe", params={"expected_revision": revision})
        self.assertEqual(result.status_code, 400)
        self.assertIn("explicit date format", result.text)
