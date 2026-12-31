"""Run with: python app/test_server.py"""
import io, json, sys, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from PIL import Image
import server


def jpeg(path, size=(64, 64), color="gold"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, "JPEG")


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.root = Path(self.tmp.name).resolve()
        jpeg(root / "orig" / "NEC-WOM-GLD18-004.JPG")
        jpeg(root / "new" / "NEC-WOM-GLD18-004_product.jpg")
        self.lib = server.Library(root / "data", ask=lambda *a: {"differences": []}, recycle=lambda p: p.unlink() or True)
        self.lib.set_folders({"original": str(root / "orig"), "mockup": str(root / "new"), "output": str(root / "out")})
        self.new = self.lib.view()["products"][0]["mockup"][0]["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_product_codes(self):
        for name, code in [("NEC-WOM-GLD18-004_product.jpg", "NEC-WOM-GLD18-004"),
                           ("BGL-WOM-STE-GLD-001-1_lifestyle.jpg", "BGL-WOM-STE-GLD-001"),
                           ("NEC-WOM-GLD18-CH-028.JPG", "NEC-WOM-GLD18-CH-028"),
                           ("IMG_3546.JPG", None)]:
            self.assertEqual(server.product_code(name), code, name)

    def test_approve_then_reject(self):
        saved = Path(self.lib.review(self.new, "approved", "")["saved"])
        self.assertTrue(saved.is_file())
        self.assertEqual(self.lib.view()["products"][0]["mockup"][0]["status"], "approved")
        self.lib.review(self.new, "rejected", "links too short")
        self.assertFalse(saved.exists())
        self.assertEqual(self.lib.view()["products"][0]["mockup"], [])
        self.assertTrue((self.root / "new" / "NEC-WOM-GLD18-004_product.jpg").is_file())    # their folder

    def test_rejecting_without_a_comment_always_gives_a_correction(self):
        self.lib.ask = lambda folder, prompt, schema=None: {"correction": "soften the shadow"}
        item = self.lib.view()["products"][0]["mockup"][0]
        self.lib.state["checks"][str(self.lib.files[item["id"]][1])] = []     # the first check found nothing
        self.assertTrue(self.lib.review(item["id"], "rejected", "")["learning"])
        originals = [self.lib.files[i["id"]][1] for i in self.lib.view()["products"][0]["original"]]
        self.lib.study_rejection("NEC-WOM-GLD18-004", originals, lambda text: None)
        self.assertEqual(self.lib.state["feedback"]["NEC-WOM-GLD18-004"], "soften the shadow")

    def test_original_file_is_served_untouched(self):
        item = self.lib.view()["products"][0]["mockup"][0]
        web = server.make_server(self.lib, 0)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{web.server_port}/img/{item['id']}?s=0") as reply:
                self.assertEqual(reply.read(), self.lib.files[item["id"]][1].read_bytes())
        finally:
            web.shutdown()
            web.server_close()

    def test_photo_properties(self):
        path = self.root / "new" / "NEC-WOM-GLD18-004_product.jpg"
        info = server.properties(path)
        self.assertEqual(info["type"], "JPG File")
        self.assertEqual(info["bytes"], path.stat().st_size)

    def test_cancel_stops_without_an_error(self):
        started, stop = threading.Event(), threading.Event()

        def slow_draw(*args):
            started.set()
            stop.wait(5)
            raise RuntimeError("agy made no picture")      # what a killed run looks like

        self.lib.ask = lambda *a: {"sheet": "one gold chain", "use": [1]}
        self.lib.draw = slow_draw
        worker = self.lib.start_generating(["NEC-WOM-GLD18-004"])
        started.wait(5)
        self.lib.cancel_generating()
        stop.set()
        worker.join()
        making = self.lib.view()["making"]
        self.assertEqual((making["running"], making["error"], making["done"]), (False, "", 0))

    def test_cancel_ends_a_running_program(self):
        run = server.generate.subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        server.generate.drawing.add(run)
        server.generate.cancel()
        self.assertIsNotNone(run.wait(10))
        server.generate.drawing.discard(run)

    def test_one_gemini_message_for_several_products(self):
        self.lib.ask = lambda *a: {"sheet": "one gold chain", "use": [1]}
        reply = self.lib.prompt_many(["NEC-WOM-GLD18-004"])
        self.assertIn("PICTURE 1: NEC-WOM-GLD18-004", reply["prompt"])
        self.assertTrue(reply["files"] and all((Path(reply["folder"]) / f).is_file() for f in reply["files"]))
        with self.assertRaises(ValueError):
            self.lib.prompt_many(["x"] * 5)

    def test_each_product_has_its_own_surface(self):
        first, second = self.lib.surface_for("ANK-WOM-COL-001"), self.lib.surface_for("ANK-WOM-COL-002")
        self.assertNotEqual(first, second)
        self.assertEqual(first, self.lib.surface_for("ANK-WOM-COL-007"))     # six surfaces, then round again

    def test_claude_words_the_correction_only_when_the_product_is_wanted(self):
        asked = []
        self.lib.ask = lambda folder, prompt, schema=None: asked.append(prompt) or {"correction": "draw a lobster clasp"}
        item = self.lib.view()["products"][0]["mockup"][0]
        self.lib.review(item["id"], "rejected", "wrong clasp")
        self.assertEqual(asked, [])                                 # rejecting alone costs nothing
        originals = [self.lib.files[i["id"]][1] for i in self.lib.view()["products"][0]["original"]]
        self.lib.study_rejection("NEC-WOM-GLD18-004", originals, lambda text: None)
        self.assertIn("wrong clasp", asked[0])
        self.assertEqual(self.lib.state["feedback"]["NEC-WOM-GLD18-004"], "draw a lobster clasp")
        self.assertEqual(self.lib.state["to_study"], {})

    def test_a_generated_picture_is_not_compared_twice(self):
        item = self.lib.view()["products"][0]["mockup"][0]
        self.lib.state["checks"][str(self.lib.files[item["id"]][1])] = ["clasp differs"]    # as after Generate
        self.lib.review(item["id"], "rejected", "")
        self.assertEqual(self.lib.state["feedback"]["NEC-WOM-GLD18-004"], "clasp differs")
        self.assertEqual(self.lib.state["to_study"], {})

    def test_rejecting_the_apps_own_copy_removes_the_file(self):
        self.lib.upload("mockup", "NEC-WOM-GLD18-004_lifestyle.jpg", (self.root / "new" / "NEC-WOM-GLD18-004_product.jpg").read_bytes())
        self.lib.scan()
        item = next(i for i in self.lib.view()["products"][0]["mockup"] if "lifestyle" in i["name"])
        copy = self.lib.files[item["id"]][1]
        self.lib.review(item["id"], "rejected", "")
        self.assertFalse(copy.exists())

    def test_never_overwrites_other_files(self):
        jpeg(self.root / "out" / "NEC-WOM-GLD18-004_product.jpg", color="red")
        before = (self.root / "out" / "NEC-WOM-GLD18-004_product.jpg").read_bytes()
        saved = Path(self.lib.review(self.new, "approved", "")["saved"])
        self.assertEqual(saved.name, "NEC-WOM-GLD18-004_product (2).jpg")
        self.assertEqual((self.root / "out" / "NEC-WOM-GLD18-004_product.jpg").read_bytes(), before)

    def test_save_folder_cannot_be_an_input(self):
        with self.assertRaises(ValueError):
            self.lib.set_folders({"original": str(self.root / "orig"), "output": str(self.root / "orig" / "x")})

    def test_extra_photos_are_matched_then_confirmed(self):
        extra = self.root / "extra"
        jpeg(extra / "IMG_1.jpg", color="blue")
        jpeg(extra / "copy" / "IMG_1 again.jpg", color="blue")      # same contents
        jpeg(extra / "IMG_2.jpg", color="green")
        jpeg(extra / "IMG_3.jpg")      # a copy of the named original: never sent to Claude
        asked = []

        def fake(folder, prompt):
            asked.append(prompt)
            return {"photos": [
                {"number": 1, "kind": "necklace", "matches": [{"code": "NEC-WOM-GLD18-004", "sure": True},
                                                              {"code": "NEC-WOM-999", "sure": True}]},
                {"number": 2, "kind": "earrings", "matches": []}]}

        self.lib.ask = fake
        self.lib.set_folders({"original": str(self.root / "orig"), "extra": str(extra)})
        self.assertEqual(self.lib.view("NEC-WOM")["pending"], 2)
        self.lib.start_matching("NEC-WOM").join()
        view = self.lib.view("NEC-WOM")
        self.assertEqual((view["job"]["error"], view["pending"], view["suggested"], len(asked)), ("", 0, 1, 1))
        found = [i for i in view["products"][0]["original"] if i.get("suggest")]
        self.assertEqual(len(found), 1)
        self.assertEqual(len(view["unmatched"]), 1)
        self.assertEqual(self.lib.view("EAR-WOM")["pending"], 1)    # only the earring is worth a look
        self.lib.confirm(found[0]["id"], "NEC-WOM-GLD18-004", False)
        self.assertEqual(self.lib.view("NEC-WOM")["suggested"], 0)
        self.lib.remove_extra(str(extra.resolve()))
        self.assertTrue((extra / "IMG_1.jpg").is_file())            # the person's files stay

    def test_generate_describes_draws_and_compares(self):
        asked, drawn = [], []

        def fake_ask(folder, prompt, schema=None):
            asked.append(prompt)
            return ({"sheet": "one gold chain", "use": [1, 9]} if "product sheet" in prompt
                    else {"differences": ["clasp differs"]})

        def fake_draw(images, prop, text, out):
            drawn.append((len(images), text))
            if len(drawn) == 1:
                raise server.generate.ServiceBusy("busy")
            jpeg(out)

        self.lib.ask, self.lib.draw, self.lib.busy_wait = fake_ask, fake_draw, 0
        self.lib.review(self.new, "rejected", "make the links longer")
        self.lib.start_generating(["NEC-WOM-GLD18-004"]).join()
        view = self.lib.view()
        self.assertEqual((view["making"]["error"], view["making"]["done"]), ("", 1))
        self.assertIn("make the links longer", drawn[-1][1])
        made = [i for i in view["products"][0]["mockup"] if i["differences"]]
        self.assertEqual(made[0]["differences"], ["clasp differs"])
        self.lib.start_generating(["NEC-WOM-GLD18-004"]).join()
        self.assertEqual(sum("product sheet" in p for p in asked), 1)      # the sheet is reused

        copied = self.lib.prompt("NEC-WOM-GLD18-004")
        self.assertIn("one gold chain", copied["prompt"])
        self.assertTrue(copied["files"] and all((Path(copied["folder"]) / f).is_file() for f in copied["files"]))
        self.assertTrue(copied["save_as"].startswith("NEC-WOM-GLD18-004_product"))
        self.assertIn(str(self.lib.free_name("NEC-WOM-GLD18-004")), copied["prompt"])

        def out_of_quota(*args):
            raise server.generate.QuotaUsedUp("quota used up")

        self.lib.draw = out_of_quota
        self.lib.start_generating(["NEC-WOM-GLD18-004"]).join()
        self.assertIn("quota", self.lib.view()["making"]["error"])

    def test_other_websites_are_refused(self):
        httpd = server.make_server(self.lib, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        body = json.dumps({"id": self.new, "status": "approved"}).encode()

        def status(path, data=None, headers={}):
            try:
                return urllib.request.urlopen(urllib.request.Request(base + path, data, headers)).status
            except urllib.error.HTTPError as e:
                return e.code

        self.assertEqual(status("/api/review", body), 403)                       # no header
        self.assertEqual(status("/api/state", headers={"Host": "evil.test"}), 403)
        self.assertEqual(status("/../server.py"), 404)
        self.assertEqual(status(f"/img/{self.new}?s=400"), 200)
        self.assertEqual(status("/api/review", body, {"X-Canvas": "1"}), 200)
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    unittest.main()
