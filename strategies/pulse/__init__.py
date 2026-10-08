"""Strategy package; importing it does not initialize market data."""
def __getattr__(name):
    from importlib import import_module
    module = import_module(__name__ + ".strategy")
    return getattr(module, "pulse_strategy" if name == "run" else name)
