from plat_optics.app.application import DesktopApplication, install_exception_hook


def run() -> int:
    install_exception_hook()
    app = DesktopApplication()
    return app.run()

