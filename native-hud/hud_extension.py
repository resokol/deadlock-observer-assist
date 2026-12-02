"""Install Constellation's operator controls before the native manager starts."""

def install():
    from observer_assist.hud_manager import HudManager
    from hud_controls import install_class

    install_class(HudManager)
