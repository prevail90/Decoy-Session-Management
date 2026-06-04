from dataclasses import dataclass
from os import getenv
from time import sleep, time
from uuid import uuid4

import docker
from docker.errors import DockerException, NotFound


@dataclass
class AndroidLaunch:
    provider_session_id: str
    container_name: str
    screen_url: str


class AndroidProvider:
    def start(self, case_id: str, persona_id: str) -> AndroidLaunch:
        raise NotImplementedError

    def stop(self, provider_session_id: str) -> None:
        raise NotImplementedError

    def destroy(self, provider_session_id: str) -> None:
        raise NotImplementedError

    def screen_png(self, provider_session_id: str) -> bytes:
        raise NotImplementedError

    def tap(self, provider_session_id: str, x: int, y: int) -> None:
        raise NotImplementedError

    def swipe(self, provider_session_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
        raise NotImplementedError

    def keyevent(self, provider_session_id: str, key: str) -> None:
        raise NotImplementedError

    def text(self, provider_session_id: str, value: str) -> None:
        raise NotImplementedError


class MockAndroidProvider(AndroidProvider):
    def start(self, case_id: str, persona_id: str) -> AndroidLaunch:
        suffix = str(uuid4())[:8]
        return AndroidLaunch(
            provider_session_id=f"mock-redroid-{suffix}",
            container_name=f"dsms-redroid-{case_id[:8]}-{suffix}",
            screen_url=f"/api/android/mock-screen/{suffix}",
        )

    def stop(self, provider_session_id: str) -> None:
        return None

    def destroy(self, provider_session_id: str) -> None:
        return None

    def screen_png(self, provider_session_id: str) -> bytes:
        return b""

    def tap(self, provider_session_id: str, x: int, y: int) -> None:
        return None

    def swipe(self, provider_session_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
        return None

    def keyevent(self, provider_session_id: str, key: str) -> None:
        return None

    def text(self, provider_session_id: str, value: str) -> None:
        return None


class DockerRedroidProvider(AndroidProvider):
    """Docker-backed redroid lifecycle provider.

    This talks to the Docker socket mounted into the backend container. Treat that
    socket as privileged infrastructure and expose it only on controlled hosts.
    """

    def __init__(self) -> None:
        self.client = docker.from_env()

    def _bool_env(self, name: str, default: bool = False) -> bool:
        value = getenv(name)
        if value is None:
            return default
        return value.lower() in {"1", "true", "yes", "on"}

    def _boot_args(self) -> list[str]:
        configured = getenv("REDROID_BOOT_ARGS")
        if configured:
            return [arg for arg in configured.split() if arg]
        return [
            "androidboot.use_memfd=true",
            "androidboot.redroid_gpu_mode=guest",
            "androidboot.redroid_width=720",
            "androidboot.redroid_height=1280",
            "androidboot.redroid_dpi=320",
        ]

    def _wait_for_android_boot(self, container) -> None:
        deadline = time() + int(getenv("REDROID_BOOT_WAIT_SECONDS", "120"))
        last_output = ""
        while time() < deadline:
            container.reload()
            if container.status != "running":
                raise RuntimeError(f"redroid container exited before Android booted; status={container.status}")
            result = container.exec_run(["getprop", "sys.boot_completed"])
            last_output = result.output.decode(errors="replace").strip()
            if result.exit_code == 0 and last_output == "1":
                return
            sleep(2)
        raise RuntimeError(f"redroid Android did not finish booting; sys.boot_completed={last_output or 'unset'}")

    def _running_container(self, provider_session_id: str):
        container = self.client.containers.get(provider_session_id)
        container.reload()
        if container.status != "running":
            raise RuntimeError(f"redroid container is not running; status={container.status}")
        return container

    def _exec_android(self, provider_session_id: str, command: list[str]) -> bytes:
        try:
            container = self._running_container(provider_session_id)
            result = container.exec_run(command)
            if result.exit_code != 0:
                detail = result.output.decode(errors="replace")
                raise RuntimeError(f"Android command failed: {' '.join(command)} {detail}")
            return result.output
        except NotFound as exc:
            raise RuntimeError("redroid container not found") from exc
        except DockerException as exc:
            raise RuntimeError(f"Unable to control redroid container: {exc}") from exc

    def start(self, case_id: str, persona_id: str) -> AndroidLaunch:
        image = getenv("REDROID_IMAGE", "redroid/redroid:13.0.0-latest")
        suffix = str(uuid4())[:8]
        name = f"dsms-redroid-{case_id[:8]}-{suffix}"
        labels = {
            "dsms.managed": "true",
            "dsms.case_id": case_id,
            "dsms.persona_id": persona_id,
            "dsms.disposable": "true",
        }
        ports = {"5555/tcp": None} if self._bool_env("REDROID_PUBLISH_ADB", False) else None
        volumes = {}
        data_volume = getenv("REDROID_DATA_VOLUME")
        if data_volume:
            volumes[data_volume] = {"bind": "/data", "mode": "rw"}

        try:
            if self._bool_env("REDROID_PULL_IMAGE", False):
                self.client.images.pull(image)
            else:
                self.client.images.get(image)
            container = self.client.containers.run(
                image,
                command=self._boot_args(),
                detach=True,
                name=name,
                privileged=self._bool_env("REDROID_PRIVILEGED", True),
                labels=labels,
                ports=ports,
                volumes=volumes or None,
                environment={
                    "DSMS_CASE_ID": case_id,
                    "DSMS_PERSONA_ID": persona_id,
                    "DSMS_DISPOSABLE": "true",
                },
            )
            self._wait_for_android_boot(container)
        except DockerException as exc:
            raise RuntimeError(f"Unable to start redroid container: {exc}") from exc

        gateway = getenv("SCRCPY_WEBRTC_GATEWAY_URL", "").rstrip("/")
        screen_url = f"{gateway}/sessions/{name}" if gateway else ""
        return AndroidLaunch(
            provider_session_id=container.id,
            container_name=name,
            screen_url=screen_url,
        )

    def stop(self, provider_session_id: str) -> None:
        try:
            container = self.client.containers.get(provider_session_id)
            container.stop(timeout=int(getenv("REDROID_STOP_TIMEOUT", "20")))
        except NotFound:
            return None
        except DockerException as exc:
            raise RuntimeError(f"Unable to stop redroid container: {exc}") from exc

    def destroy(self, provider_session_id: str) -> None:
        try:
            container = self.client.containers.get(provider_session_id)
            container.remove(force=True, v=True)
        except NotFound:
            return None
        except DockerException as exc:
            raise RuntimeError(f"Unable to destroy redroid container: {exc}") from exc

    def screen_png(self, provider_session_id: str) -> bytes:
        output = self._exec_android(provider_session_id, ["screencap", "-p"])
        if not output:
            raise RuntimeError("unable to capture Android screen")
        return output

    def tap(self, provider_session_id: str, x: int, y: int) -> None:
        self._exec_android(provider_session_id, ["input", "tap", str(x), str(y)])

    def swipe(self, provider_session_id: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int) -> None:
        self._exec_android(provider_session_id, ["input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms)])

    def keyevent(self, provider_session_id: str, key: str) -> None:
        allowed = {
            "HOME": "KEYCODE_HOME",
            "BACK": "KEYCODE_BACK",
            "RECENTS": "KEYCODE_APP_SWITCH",
            "ENTER": "KEYCODE_ENTER",
            "POWER": "KEYCODE_POWER",
            "WAKEUP": "KEYCODE_WAKEUP",
        }
        if key not in allowed:
            raise RuntimeError("Unsupported Android key")
        self._exec_android(provider_session_id, ["input", "keyevent", allowed[key]])

    def text(self, provider_session_id: str, value: str) -> None:
        cleaned = value[:240].replace(" ", "%s").replace("\n", "%n")
        self._exec_android(provider_session_id, ["input", "text", cleaned])


def get_android_provider() -> AndroidProvider:
    provider = getenv("ANDROID_PROVIDER", "mock")
    if provider == "docker-redroid":
        return DockerRedroidProvider()
    return MockAndroidProvider()
