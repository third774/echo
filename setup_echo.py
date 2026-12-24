"""Print one Echo YAML document. Never open a Hermes home or request secrets."""
import argparse
import os
from pathlib import Path
import re
import sys

import yaml


def ask(label, default=''):
    hint = f' [{default}]' if default else ''
    print(f'{label}{hint}: ', file=sys.stderr, end='', flush=True)
    return input().strip() or default


def identifier(value):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', value):
        raise ValueError('Use 1–64 ASCII letters, digits, underscores or hyphens.')
    return value


def name(label):
    value = ask(label)
    if not 1 <= len(value) <= 64 or not value.isprintable() or not value[0].isalnum():
        raise ValueError('Use a printable name starting with a letter or digit (max 64).')
    return value


def number(label, low, high, default=''):
    value = ask(label, default)
    if not re.fullmatch('[0-9]{1,10}', value) or not low <= int(value) <= high:
        raise ValueError(f'{label} must be an integer from {low} to {high}.')
    return int(value)


def peer(channel, role):
    channel = identifier(channel)
    uid = number(f'{role} Linux UID (id -u on that account)', 1, 4294967294)
    key = 'ECHO_BRIDGE_' + channel.upper().replace('-', '_')
    print(f'Share a unique secret via {key} on both sides.', file=sys.stderr)
    return dict(channel=channel, uid=uid, key_env=key)


def receiver():
    link = peer(ask('Unique channel'), 'Sender')
    sender_id = identifier(ask('Sender ID to allow in ECHO_ALLOWED_USERS', 'ring'))
    default_name = name('Spoken name for this account’s default profile')
    auto = ask('Expose ALL served named profiles, including future ones? yes/no', 'no').lower()
    if auto not in ('yes', 'no'):
        raise ValueError('Answer yes or no.')
    extra = dict(receiver=link, sender_id=sender_id, default_name=default_name,
                 auto_profiles=auto == 'yes')
    print('Merge platforms.echo once in the account gateway. Preserve other settings.', file=sys.stderr)
    return {'platforms': {'echo': {'enabled': True, 'extra': extra}}}


def sender():
    gateways = []
    while True:
        channel = ask('Next channel (blank to finish)' if gateways else 'Receiver channel')
        if gateways and not channel:
            break
        link = peer(channel, 'Receiver')
        if any(link['key_env'] == other['key_env'] for other in gateways):
            raise ValueError('Duplicate channel or bridge variable. Choose distinct channels.')
        gateways.append(link)

    python = Path(ask('Absolute path to worker venv Python'))
    if not python.is_absolute() or not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError('Expected an absolute path to an executable worker Python.')
    model = Path(ask('Absolute path to Parakeet model directory'))
    if not model.is_absolute():
        raise ValueError('Model path must be absolute.')
    for file in ('nemo128.onnx', 'encoder-model.int8.onnx', 'decoder_joint-model.int8.onnx', 'vocab.txt'):
        if not (model / file).is_file() or not os.access(model / file, os.R_OK):
            raise ValueError(f'Missing or unreadable model file: {file}')
    port = number('Loopback port', 1024, 65535, '8976')
    fallback = name('Default agent (exact discovered name)')
    print('Use sender.yaml with serve.py and ECHO_SIGNING_SECRET. Dry run only.', file=sys.stderr)
    return dict(python=str(python), model=str(model), gateways=gateways, port=port,
                default_agent=fallback, dry_run=True)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    print('No secrets. YAML only on stdout. See docs/setup.md.', file=sys.stderr)
    try:
        role = ask('Role: receiver or sender')
        if role == 'receiver':
            config = receiver()
        elif role == 'sender':
            config = sender()
        else:
            raise ValueError('Choose receiver or sender.')
    except (EOFError, KeyboardInterrupt):
        sys.exit('Cancelled; no YAML generated.')
    except ValueError as error:
        sys.exit(str(error))
    print(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), end='')


if __name__ == '__main__':
    main()
