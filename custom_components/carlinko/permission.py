"""Per-vehicle permission alerts and anonymous counters for this loaded entry."""

from __future__ import annotations

from collections import Counter
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant

from .api import ControlResult


class PermissionAlerts:
    """Keep one notice per anonymous car label, with no stored account or vehicle data."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._active: dict[str, tuple[str, str]] = {}
        self._counts: dict[str, Counter[str]] = {}

    def denied(self, label: str, outcome: str) -> None:
        self._counts.setdefault(label, Counter())[outcome] += 1
        active = self._active.get(label)
        if active and active[1] == outcome:
            return
        notice_id = active[0] if active else f"carlinko_permission_{uuid4().hex}"
        self._active[label] = notice_id, outcome
        thai = self.hass.config.language.startswith("th")
        limited = outcome == "login_limited"
        if thai:
            title = f"CarLinko · รถคันที่ {label.split()[-1]} ปฏิเสธคำสั่ง (44)"
            message = (
                "ถึงขีดจำกัดการล็อกอินอัตโนมัติแล้ว รอหนึ่งชั่วโมงก่อนลองอีกครั้ง"
                if limited
                else "หากพบปัญหาซ้ำ ให้ดาวน์โหลดข้อมูลวิเคราะห์ก่อนปิด CarLinko จากนั้น"
                "ไปที่ **Settings → Devices & services → CarLinko → ⋮ → Disable** "
                "แล้วใช้บัญชีเดียวกับ Home Assistant เข้าแอป CarLinko บนมือถือ เปิดหน้ารถและรอสักครู่ "
                "ออกจากระบบในแอปก่อนกด **Enable** ใน Home Assistant ไม่ต้องลบ integration"
            )
            message += "\n\n[วิธีแก้และตรวจสิทธิ์](https://thititongumpun.github.io/ha-carlinko/th/#faq)"
        else:
            title = f"CarLinko · {label} refused a command (44)"
            message = (
                "The automatic login limit was reached. Wait an hour before trying again."
                if limited
                else "If this keeps happening, download diagnostics before disabling CarLinko. "
                "Go to **Settings → Devices & services → CarLinko → ⋮ → Disable**. "
                "Sign in to the CarLinko phone app with the account Home Assistant uses. "
                "Open the vehicle page and wait a few minutes. Sign out of the app before "
                "choosing **Enable** in Home Assistant. Keep the integration installed."
            )
            message += "\n\n[Recovery and permissions](https://thititongumpun.github.io/ha-carlinko/#faq)"
        persistent_notification.async_create(self.hass, message, title, notice_id)

    def record_result(self, label: str, result: ControlResult) -> None:
        if result == ControlResult.RECOVERED:
            self._counts.setdefault(label, Counter())[result.value] += 1
        if result in (ControlResult.CONFIRMED, ControlResult.RECOVERED):
            self._dismiss(label)

    def _dismiss(self, label: str) -> None:
        if active := self._active.pop(label, None):
            persistent_notification.async_dismiss(self.hass, active[0])

    def unload(self) -> None:
        for label in list(self._active):
            self._dismiss(label)

    def diagnostics(self) -> dict:
        """Allow only anonymous labels, fixed outcome names and counts."""
        return {
            label: {"counts": dict(counts), "unresolved": label in self._active}
            for label, counts in self._counts.items()
        }
