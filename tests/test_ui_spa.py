import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from software_factory.api import create_app, create_private_app
from software_factory.config import Settings
from software_factory.orchestration.webhook_store import WebhookStore
from software_factory.ui.http_api import UiBackend

from tests.ui_fixtures import FakeVisibilityClient

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SEGREDO = "conteudo-secreto-fora-do-dist"


class SpaTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.dist = os.path.join(self.dir, "dist")
        os.makedirs(os.path.join(self.dist, "assets"))
        with open(os.path.join(self.dist, "index.html"), "w") as f:
            f.write('<!doctype html><div id="root">SPA</div>')
        with open(os.path.join(self.dist, "assets", "app.js"), "w") as f:
            f.write("console.log(1)")
        with open(os.path.join(self.dir, "segredo.txt"), "w") as f:
            f.write(SEGREDO)

    def settings(self, dist: str | None = None) -> Settings:
        return Settings(
            linear_webhook_secret="s",
            api_token=TOKEN,
            token_usage_db=os.path.join(self.dir, "token_usage.db"),
            ui_dist_dir=self.dist if dist is None else dist,
        )

    def client(self, dist: str | None = None) -> TestClient:
        db = os.path.join(self.dir, "ui.db")
        backend = UiBackend(
            db_path=db,
            log_dir=os.path.join(self.dir, "session-logs"),
            temporal_ui_url="http://ui:8233",
            webhook_store=WebhookStore(db),
        )
        app = create_private_app(
            self.settings(dist), temporal_client=FakeVisibilityClient(), ui_backend=backend
        )
        return TestClient(app)

    def test_raiz_devolve_index(self) -> None:
        response = self.client().get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("SPA", response.text)

    def test_rota_profunda_devolve_index(self) -> None:
        client = self.client()
        for path in ("/executions/PER-12", "/settings"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn("SPA", response.text)

    def test_index_sem_cache(self) -> None:
        client = self.client()
        for path in ("/", "/executions/PER-12"):
            self.assertEqual(client.get(path).headers["cache-control"], "no-cache", path)

    def test_head_na_raiz(self) -> None:
        client = self.client()
        self.assertEqual(client.head("/").status_code, 200)
        self.assertEqual(client.head("/api").status_code, 404)
        self.assertEqual(client.head("/api/nao-existe").status_code, 404)

    def test_asset_servido(self) -> None:
        response = self.client().get("/assets/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "console.log(1)")
        self.assertIn("javascript", response.headers["content-type"])

    def test_asset_inexistente_404(self) -> None:
        self.assertEqual(self.client().get("/assets/nao-existe.js").status_code, 404)

    def test_api_inexistente_nao_cai_no_index(self) -> None:
        client = self.client()
        response = client.get("/api/nao-existe", headers=AUTH)
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())
        self.assertEqual(client.get("/api").status_code, 404)

    def test_api_continua_protegida(self) -> None:
        client = self.client()
        self.assertEqual(client.get("/api/header").status_code, 401)
        self.assertEqual(client.get("/api/header", headers=AUTH).status_code, 200)

    def test_traversal_nao_sai_do_dist(self) -> None:
        client = self.client()
        for path in ("/..%2fsegredo.txt", "/assets/..%2f..%2fsegredo.txt"):
            response = client.get(path)
            self.assertIn(response.status_code, (200, 404), path)
            self.assertNotIn(SEGREDO, response.text, path)

    def test_byte_nulo_e_caminho_longo_caem_no_index(self) -> None:
        client = self.client()
        for path in ("/%00", "/a%00b", "/" + "a" * 5000):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path[:20])
            self.assertIn("SPA", response.text)

    def test_sem_dist_api_funciona(self) -> None:
        empty = os.path.join(self.dir, "vazio")
        os.makedirs(empty)
        client = self.client(empty)
        self.assertEqual(client.get("/").status_code, 404)
        self.assertEqual(client.get("/api/header", headers=AUTH).status_code, 200)

    def test_app_publico_sem_spa(self) -> None:
        client = TestClient(create_app(self.settings()))
        self.assertEqual(client.get("/").status_code, 404)


if __name__ == "__main__":
    unittest.main()
