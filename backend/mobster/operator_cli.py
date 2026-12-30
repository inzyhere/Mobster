"""Owner-run offline CLI. Never run from a public request or CI against production.

Prepare a short-lived public registration bundle, transfer its contents to the
verified admin device, then complete using the untouched local bundle, device
response and local TOTP setup. No command enables a deployed admin account.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import stat
import sys
import time
import uuid

from .factor_login import configured_factor_login
from .operator_login import _b64,_from_token
from .operator_provisioning import (EnrollmentBundle,_key,_offline_owner,authenticator_setup,
    prepare_registration,provision_disabled,recovery_lock,verify_registration_bundle)
from .passkey_config import configured_passkey_service


MAX_FILE=131072


def _read_private(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as source:
        meta=os.fstat(source.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.getuid() or meta.st_mode & 0o077
                or meta.st_size>MAX_FILE):
            raise ValueError('use a regular owner-only local file (chmod 600)')
        raw=source.read(MAX_FILE+1)
        if len(raw)>MAX_FILE:
            raise ValueError('operator file too large')
    obj=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
    if not isinstance(obj,dict):
        raise ValueError('invalid operator file')
    return obj


def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError('duplicate operator file field')
        result[k]=v
    return result


def _write_private(path,obj):
    encoded=json.dumps(obj,separators=(',',':'),ensure_ascii=True).encode('utf-8')
    if len(encoded)>MAX_FILE:
        raise ValueError('operator file too large')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as out:
        out.write(encoded);out.flush();os.fsync(out.fileno())


def _decode(value,minimum,maximum):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',value) or len(value)>2*maximum:
        raise ValueError('invalid public proof encoding')
    raw=base64.urlsafe_b64decode(value+'='*((-len(value))%4))
    if not minimum<=len(raw)<=maximum or _b64(raw)!=value:
        raise ValueError('invalid public proof encoding')
    return raw


def _load_bundle(path,account,origin):
    raw=_read_private(path)
    if set(raw)!={'accountId','generation','deviceId','devicePublicKeySpki','origin','challenge','expiresAt','publicKey'}:
        raise ValueError('invalid registration bundle')
    subject=uuid.UUID(raw['accountId'])
    generation=raw['generation']
    device=uuid.UUID(raw['deviceId'])
    public=_decode(raw['devicePublicKeySpki'],64,256);_key(public)
    _from_token(raw['challenge'])
    now=int(time.time())
    if (subject!=account or raw['origin']!=origin or type(generation) is not int or not 1<=generation<=2**63-1
        or type(raw['expiresAt']) is not int or not now<raw['expiresAt']<=now+300):
        raise ValueError('registration bundle expired or identity mismatch')
    opts=raw['publicKey']
    if (opts['rp']['id']!='admin.mobster.online' or opts['challenge']!=raw['challenge']
        or opts['user']['id']!=_b64(account.bytes) or opts['authenticatorSelection']['userVerification']!='required'):
        raise ValueError('registration options mismatch')
    return EnrollmentBundle(subject,generation,device,public,origin,raw['challenge'],raw['expiresAt'],opts)


def _confirm(tty_in,tty_out,account,action):
    tty_out.write(f'Confirm offline {action}. Verify immutable owner UUID out of band: {account}\n')
    tty_out.write(f'Type {action} {account}: ');tty_out.flush()
    if tty_in.readline().strip()!=f'{action} {account}':
        raise PermissionError('owner confirmation failed')


def _config():
    consumer=configured_passkey_service(os.environ)
    if consumer is None:
        raise RuntimeError('consumer scope required for separation check')
    origin=os.environ.get('MOBSTER_OPERATOR_ANDROID_ORIGIN','')
    if (os.environ.get('MOBSTER_OPERATOR_RP_ID')!='admin.mobster.online'
        or not re.fullmatch(r'android:apk-key-hash:[A-Za-z0-9_-]{43}',origin)
        or origin in consumer.expected_origins or consumer.rp_id=='admin.mobster.online'):
        raise ValueError('distinct operator RP and signing origin required')
    return consumer,origin


def _operator_keyring():
    config=configured_factor_login({'MOBSTER_FACTOR_KEYRING_JSON':os.environ.get('MOBSTER_OPERATOR_FACTOR_KEYRING_JSON',''),
                                   'MOBSTER_FACTOR_ACTIVE_KEY_ID':os.environ.get('MOBSTER_OPERATOR_FACTOR_ACTIVE_KEY_ID','')})
    consumer=configured_factor_login(os.environ)
    if config is None or (consumer is not None and config.store.keyring.shares_key_material(consumer.store.keyring)):
        raise ValueError('separate operator key custody required')
    return config.store.keyring


def run(argv=None):
    parser=argparse.ArgumentParser(description='Offline owner operator preparation, disabled-only provisioning, and recovery lock')
    parser.add_argument('operation',choices=('prepare','complete','recovery-lock'))
    parser.add_argument('--account-id',required=True,type=uuid.UUID)
    parser.add_argument('--device-binding')
    parser.add_argument('--bundle')
    parser.add_argument('--response')
    parser.add_argument('--change-ref')
    args=parser.parse_args(argv)
    # Only the actual infrastructure custodian can use its migration-owner DSN.
    # No DSN CLI argument, public runtime fallback or automatic activation.
    dsn=os.environ.get('MOBSTER_MIGRATION_DATABASE_URL','')
    if not dsn:
        raise RuntimeError('offline migration owner connection required')
    import psycopg
    with open('/dev/tty','r',encoding='utf-8') as tty_in, open('/dev/tty','w',encoding='utf-8') as tty_out:
        _confirm(tty_in,tty_out,args.account_id,args.operation)
        if args.operation=='recovery-lock':
            with psycopg.connect(dsn) as db:
                result=recovery_lock(db,args.account_id,args.change_ref)
            tty_out.write(f"Operator locked. New generation {result['generation']}. No activation.\n");tty_out.flush()
            return
        consumer,origin=_config()
        if not args.bundle:
            raise ValueError('local bundle path required')
        if args.operation=='prepare':
            if not args.device_binding:
                raise ValueError('verified device binding required')
            binding=_read_private(args.device_binding)
            if set(binding)!={'deviceId','devicePublicKeySpki'}:
                raise ValueError('invalid device binding')
            device_id=uuid.UUID(binding['deviceId']); public=_decode(binding['devicePublicKeySpki'],64,256)
            tty_out.write(f'Compare device UUID and public binding SHA256 against the admin device: {device_id}\n')
            import hashlib
            tty_out.write(hashlib.sha256(public).hexdigest()+'\nType verified after comparing: ');tty_out.flush()
            if tty_in.readline().strip()!='verified':
                raise PermissionError('device verification required')
            with psycopg.connect(dsn) as db,db.cursor() as cur:
                _offline_owner(cur)
                cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active'",(args.account_id,))
                if cur.fetchone() is None:
                    raise PermissionError('verified active owner unavailable')
                cur.execute("SELECT account_id,generation,enabled FROM mobster_operator_authority WHERE singleton")
                row=cur.fetchone()
                if row and (row[0]!=args.account_id or row[2]):
                    raise PermissionError('operator recovery lock required')
                if row:
                    cur.execute("SELECT 1 FROM mobster_auth_factor WHERE account_id=%s AND purpose='operator'",(args.account_id,))
                    if cur.fetchone():
                        raise PermissionError('existing operator factor requires recovery lock')
                generation=row[1] if row else 1
            bundle=prepare_registration(args.account_id,device_id,public,origin,generation,
                   consumer_rp=consumer.rp_id,consumer_origins=consumer.expected_origins)
            _write_private(args.bundle,bundle.public_payload())
            tty_out.write('Registration challenge prepared. Retain untouched local bundle; transfer only its public contents to the verified device within five minutes.\n');tty_out.flush()
            return
        if not args.response:
            raise ValueError('device registration response required')
        bundle=_load_bundle(args.bundle,args.account_id,origin)
        response=_read_private(args.response)
        if set(response)!={'credentialJson','signature'}:
            raise ValueError('invalid device response')
        verified=verify_registration_bundle(bundle,response['credentialJson'],_decode(response['signature'],8,72))
        if verified is None:
            raise PermissionError('registration or device proof rejected')
        keyring=_operator_keyring()
        seed,setup=authenticator_setup()
        # The live setup secret is displayed only through local TTY, never
        # stdout, command history, saved JSON, application logs or API.
        tty_out.write('Add this local setup URI to Google Authenticator. Do not share or save it in the registration files.\n')
        tty_out.write(setup+'\n');tty_out.flush()
        code=getpass.getpass('Current six-digit authenticator code: ',stream=tty_out)
        with psycopg.connect(dsn) as db:
            result=provision_disabled(db,verified,keyring,seed,code,args.change_ref)
        tty_out.write(f"Operator credentials provisioned, generation {result['generation']}; still disabled.\n");tty_out.flush()


def main():
    try:
        run()
    except (Exception,KeyboardInterrupt):
        # Even a driver/validation exception may contain a DSN or private data.
        print('Offline operator action did not complete. Verify the local protected inputs and owner connection.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
