import datetime as dt
import unittest

import tick

UTC = dt.timezone.utc


class Slot(unittest.TestCase):
    def test_inverno_e_estate(self):
        self.assertEqual(tick.slot(dt.datetime(2026, 11, 19, 9, 15, 3, tzinfo=UTC)), "10:15")   # CET
        self.assertEqual(tick.slot(dt.datetime(2027, 7, 1, 8, 15, 3, tzinfo=UTC)), "10:15")     # CEST

    def test_arrotonda_anticipo_e_ritardo(self):
        self.assertEqual(tick.slot(dt.datetime(2026, 11, 19, 9, 14, 40, tzinfo=UTC)), "10:15")
        self.assertEqual(tick.slot(dt.datetime(2026, 11, 19, 9, 17, 20, tzinfo=UTC)), "10:15")
        self.assertEqual(tick.slot(dt.datetime(2026, 11, 19, 9, 17, 40, tzinfo=UTC)), "10:20")

    def test_mezzanotte(self):
        self.assertEqual(tick.slot(dt.datetime(2026, 11, 19, 22, 58, 0, tzinfo=UTC)), "00:00")


class Orari(unittest.TestCase):
    def test_file_valido(self):
        self.assertEqual(tick.validate(tick.load()), [])

    def test_errori(self):
        cfg = {"owner": "x", "jobs": [{"ora": "10:12", "repo": "a", "workflow": "w.yml"},
                                       {"ora": "25:00", "repo": "a", "workflow": "w.yml"},
                                       {"ora": "10:15", "repo": "a", "workflow": "w.yml", "inputs": {"x": True}},
                                       {"ora": "10:20", "repo": "a", "workflow": "w.yml"},
                                       {"ora": "10:20", "repo": "A", "workflow": "w.yml"}]}
        errs = " | ".join(tick.validate(cfg))
        for frag in ("multipla di 5", "non valida", "oggetto di stringhe", "doppione"):
            self.assertIn(frag, errs)

    def test_render_podcast_alle_20(self):
        giri = tick.due(tick.load(), "20:00")
        pvl = [j for j in giri if j["repo"] == "PodcastViewLens"]
        self.assertEqual(pvl, [{"ora": "20:00", "repo": "PodcastViewLens", "workflow": "marketing-render.yml",
                                "inputs": {"azione": "genera", "publish_assets": "true", "anteprima": "true"}}])


class Recupero(unittest.TestCase):
    def test_tick_perso(self):
        self.assertEqual(tick.mancanti("09:45", ["09:30", "09:35"]), ["09:40"])

    def test_due_persi(self):
        self.assertEqual(tick.mancanti("09:45", ["09:20", "09:30"]), ["09:35", "09:40"])

    def test_nessun_buco(self):
        self.assertEqual(tick.mancanti("09:45", ["09:35", "09:40"]), [])

    def test_primo_tick_del_mattino_non_recupera_la_notte(self):
        self.assertEqual(tick.mancanti("06:00", ["23:55"]), [])

    def test_massimo_tre_slot(self):
        self.assertEqual(tick.mancanti("09:45", ["09:20"]), ["09:30", "09:35", "09:40"])

    def test_run_in_coda_non_contano_come_partite(self):
        # guasto di Actions del 07/12/2026: 20:15, 20:20, 20:25 create ma mai partite
        self.assertEqual(tick.mancanti("20:30", ["20:10"], ["20:10", "20:15", "20:20", "20:25"]),
                         ["20:15", "20:20", "20:25"])

    def test_ticker_attivo_anche_se_solo_run_in_coda(self):
        self.assertEqual(tick.mancanti("20:30", [], ["20:25"]), ["20:15", "20:20", "20:25"])

    def test_partita(self):
        self.assertTrue(tick.partita({"status": "completed", "conclusion": "success"}))
        self.assertTrue(tick.partita({"status": "completed", "conclusion": "failure"}))  # ha lanciato qualcosa
        self.assertTrue(tick.partita({"status": "in_progress", "conclusion": None}))
        self.assertFalse(tick.partita({"status": "queued", "conclusion": None}))
        self.assertFalse(tick.partita({"status": "completed", "conclusion": "startup_failure"}))
        self.assertFalse(tick.partita({"status": "completed", "conclusion": "cancelled"}))

    def _main(self, runs, adesso):
        import contextlib, io, json, os
        os.environ["RUNS_JSON"] = json.dumps(runs)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = tick.main(["--dry-run", "--adesso", adesso])
        finally:
            os.environ.pop("RUNS_JSON")
        self.assertEqual(rc, 0)
        return buf.getvalue()

    def test_main_recupera(self):
        out = self._main([{"created_at": "2026-11-19T18:45:02Z", "status": "completed", "conclusion": "success"},
                          {"created_at": "2026-11-19T18:50:01Z", "status": "completed", "conclusion": "success"}],
                         "2026-11-19T19:00:03Z")
        self.assertIn("Slot 19:55 senza run", out)

    def test_main_recupera_run_rimaste_in_coda(self):
        ok = {"status": "completed", "conclusion": "success"}
        coda = {"status": "queued", "conclusion": None}
        out = self._main([dict(ok, created_at="2026-12-07T19:10:33Z"), dict(coda, created_at="2026-12-07T19:15:34Z"),
                          dict(coda, created_at="2026-12-07T19:20:34Z"), dict(coda, created_at="2026-12-07T19:25:24Z")],
                         "2026-12-07T19:30:48Z")
        for s in ("20:15", "20:20", "20:25"):
            self.assertIn(f"Slot {s} senza run partita", out)

    def test_main_run_in_ritardo_gia_recuperata_non_rilancia(self):
        # la run delle 20:00 resta in coda; quella delle 20:05 parte e la recupera; poi parte anche quella delle 20:00
        out = self._main([{"created_at": "2026-12-07T18:50:00Z", "status": "completed", "conclusion": "success"},
                          {"created_at": "2026-12-07T19:05:00Z", "status": "completed", "conclusion": "success"}],
                         "2026-12-07T19:00:00Z")
        self.assertIn("già lanciati", out)
        self.assertNotIn("[dry-run]", out)


class RecuperataDa(unittest.TestCase):
    C = dt.datetime(2026, 12, 7, 19, 20, 34, tzinfo=UTC)   # slot 20:20 di Roma
    OK = {"status": "completed", "conclusion": "success"}

    def test_successiva_partita_nella_finestra(self):
        runs = [dict(self.OK, created_at="2026-12-07T19:30:48Z")]
        self.assertEqual(tick.recuperata_da(self.C, self.C + dt.timedelta(minutes=40), runs), "2026-12-07T19:30:48Z")

    def test_successiva_in_coda_non_conta(self):
        runs = [{"created_at": "2026-12-07T19:25:24Z", "status": "queued", "conclusion": None}]
        self.assertIsNone(tick.recuperata_da(self.C, self.C + dt.timedelta(minutes=40), runs))

    def test_successiva_fuori_finestra_non_conta(self):
        runs = [dict(self.OK, created_at="2026-12-07T19:40:33Z")]   # 20 minuti dopo: non ci recupera
        self.assertIsNone(tick.recuperata_da(self.C, self.C + dt.timedelta(minutes=40), runs))

    def test_successiva_nata_dopo_la_nostra_partenza_non_conta(self):
        # siamo partiti in tempo (adesso = 10 s dopo la creazione della successiva): lei ci ha visti partiti
        runs = [dict(self.OK, created_at="2026-12-07T19:25:24Z")]
        adesso = dt.datetime(2026, 12, 7, 19, 25, 34, tzinfo=UTC)
        self.assertIsNone(tick.recuperata_da(self.C, adesso, runs))

    def test_precedenti_non_contano(self):
        runs = [dict(self.OK, created_at="2026-12-07T19:15:34Z")]
        self.assertIsNone(tick.recuperata_da(self.C, self.C + dt.timedelta(minutes=40), runs))


class Dispatch(unittest.TestCase):
    J = {"repo": "r", "workflow": "w.yml", "inputs": {"azione": "oggi"}}

    def test_ok_e_body(self):
        calls = []
        ok = tick.dispatch("o", self.J, "t", http=lambda u, b, t: calls.append((u, b)) or (204, ""), sleep=lambda s: 0)
        self.assertTrue(ok)
        self.assertEqual(calls, [("https://api.github.com/repos/o/r/actions/workflows/w.yml/dispatches",
                                  {"ref": "main", "inputs": {"azione": "oggi"}})])

    def test_senza_inputs_niente_campo(self):
        calls = []
        tick.dispatch("o", {"repo": "r", "workflow": "w.yml"}, "t",
                      http=lambda u, b, t: calls.append(b) or (204, ""), sleep=lambda s: 0)
        self.assertEqual(calls, [{"ref": "main"}])

    def test_5xx_riprova_4xx_no(self):
        n = []
        self.assertFalse(tick.dispatch("o", self.J, "t", http=lambda u, b, t: n.append(1) or (502, "x"), sleep=lambda s: 0))
        self.assertEqual(len(n), 3)
        n.clear()
        self.assertFalse(tick.dispatch("o", self.J, "t", http=lambda u, b, t: n.append(1) or (401, "x"), sleep=lambda s: 0))
        self.assertEqual(len(n), 1)

    def test_rete_poi_ok(self):
        seq = iter([OSError("rete"), (204, "")])

        def http(u, b, t):
            r = next(seq)
            if isinstance(r, Exception):
                raise r
            return r
        self.assertTrue(tick.dispatch("o", self.J, "t", http=http, sleep=lambda s: 0))


class Main(unittest.TestCase):
    # stdout silenziato: il messaggio ::error:: del test senza token diventerebbe un'annotazione di errore su GitHub
    def run(self, result=None):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            return super().run(result)

    def test_dry_run_senza_token(self):
        self.assertEqual(tick.main(["--dry-run", "--ora", "20:00"]), 0)

    def test_senza_token_errore(self):
        import os
        os.environ.pop("ORCH_TOKEN", None)
        self.assertEqual(tick.main(["--ora", "20:00"]), 1)

    def test_slot_vuoto_ok(self):
        self.assertEqual(tick.main(["--ora", "03:00"]), 0)


if __name__ == "__main__":
    unittest.main()
