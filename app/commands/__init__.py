"""Slash-command handler mixins for MainApp.

The command registry itself lives in ``app/command_defs.py``; the handler
mixins here (``chat``, ``tokens``, ``misc``) implement the ``/command``
branches dispatched by ``MainApp.handle_command``.
"""
