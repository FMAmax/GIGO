def pytest_configure(config):
    config.addinivalue_line("markers", "live: makes opt-in calls to an external rule provider")
