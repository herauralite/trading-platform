"""Synthetic, stateful stand-in for the API used by the account-archive acceptance run.

Every identity, login and amount here is invented. Nothing is sent anywhere: the page's requests
are answered in-process, and anything not listed is aborted.
"""
import json
import pathlib
from datetime import datetime, timezone

SITE = 'https://www.talitrade.com'
API = 'https://api.talitrade.com'


class FakeApi:
    def __init__(self, root: pathlib.Path, *, legacy=False, archive_api=True):
        self.root = root
        self.archive_api = archive_api
        # id 3 is the old login that needs its key replaced; 7 and 9 are working logins.
        self.cards = {
            3: dict(id=3, account_key='mtapi:3', masked_login='…0042', broker_name='Old Broker', currency='USD', status='needs_reauth'),
            7: dict(id=7, account_key='mtapi:7', masked_login='…1234', broker_name='Sample Broker', currency='USD', status='active'),
            9: dict(id=9, account_key='mtapi:9', masked_login='…5678', broker_name='Example Prop', currency='USD', status='active'),
        }
        self.legacy = [dict(account_id='LEG77', broker='Legacy Firm', connector_type='fundingpips_extension')] if legacy else []
        self.archived: dict[str, set] = {'900000001': set(), '900000002': set()}
        self.selected: dict[str, str | None] = {'900000001': None, '900000002': None}
        self.user = '900000001'
        self.log: list[tuple[str, str, object]] = []
        self.fail_archive = 0          # next N archive writes answer 503
        self.hold_archive = None       # callable gate, used to delay an archive answer
        self.fail_selection = 0        # next N selection writes answer 503

    def owned(self, user):
        return [k for k in [f'mtapi:{i}' for i in self.cards] + [f'legacy:{a["account_id"]}' for a in self.legacy]] if user == '900000001' else []

    def state(self, user):
        owned = self.owned(user)
        sel = self.selected[user]
        return dict(archived=sorted(a for a in self.archived[user] if a in owned),
                    selected=sel if sel in owned and sel not in self.archived[user] else None)

    def route(self, r):
        req = r.request
        url = req.url.split('#')[0].split('?')[0]
        if url.startswith(SITE + '/'):
            path = url[len(SITE) + 1:]
            f = self.root / ({'founder-beta': 'founder-beta.html', 'app': 'app.html'}.get(path, path))
            return r.fulfill(path=f) if f.is_file() else r.abort()
        if not url.startswith(API + '/'):
            return r.abort()
        path = url[len(API):]
        method = req.method

        def res(data, code=200):
            return r.fulfill(json=data, status=code, headers={
                'access-control-allow-origin': SITE, 'access-control-allow-methods': 'GET, POST, PUT, DELETE, OPTIONS',
                'access-control-allow-headers': 'authorization,content-type'})
        if method == 'OPTIONS':
            return res({})
        auth = req.headers.get('authorization', '')
        user = {'Bearer synthetic-owner': '900000001', 'Bearer synthetic-other': '900000002'}.get(auth)
        body = None
        if req.post_data:
            try:
                body = json.loads(req.post_data)
            except ValueError:
                body = req.post_data
        self.log.append((method, path, body))
        if path == '/discipline/founder-access':
            return res({'allowed': True})
        if not user:
            return res({'detail': 'no session'}, 401)
        now = datetime.now(timezone.utc).isoformat()
        if path == '/auth/me':
            return res({'user': {'telegram_user_id': user, 'first_name': 'Synthetic'}, 'accounts': self.legacy if user == '900000001' else []})
        if path == '/extension/status':
            return res({'accounts': {}, 'stale_accounts': {}})
        if path == '/connectors/matchtrader-api/connections' and method == 'GET':
            cards = list(self.cards.values()) if user == '900000001' else []
            return res({'service': {'accepting_connections': True}, 'connections': [{'id': c['id'], 'card': c} for c in cards]})
        if path == '/account-setup/profiles':
            return res({'profiles': []})
        if path.startswith('/account-workspace'):
            if not self.archive_api:
                return res({'detail': 'Not Found'}, 404)
            if path == '/account-workspace/state' and method == 'GET':
                return res(self.state(user))
            if path == '/account-workspace/archive' and method == 'PUT':
                if self.hold_archive:
                    self.hold_archive()
                if self.fail_archive:
                    self.fail_archive -= 1
                    return res({'detail': 'unavailable'}, 503)
                key = body.get('account')
                if key not in self.owned(user):
                    return res({'detail': 'Account not found'}, 404)
                (self.archived[user].add if body.get('archived') else self.archived[user].discard)(key)
                if body.get('archived') and self.selected[user] == key:
                    self.selected[user] = None
                return res({'ok': True, **self.state(user)})
            if path == '/account-workspace/selection' and method == 'PUT':
                if self.fail_selection:
                    self.fail_selection -= 1
                    return res({'detail': 'unavailable'}, 503)
                key = body.get('account')
                if key is not None and (key not in self.owned(user) or key in self.archived[user]):
                    return res({'detail': 'Account not found'}, 404)
                self.selected[user] = key
                return res({'ok': True, **self.state(user)})
        for i, c in self.cards.items():
            base = f'/connectors/matchtrader-api/connections/{i}'
            if path == base and method == 'DELETE':
                c['status'] = 'disconnected'
                del self.cards[i]
                return res({'ok': True})
            if path == base + '/snapshot' and c['status'] == 'active':
                fresh = dict(status='fresh', is_stale=False, last_success_at=now)
                bal = 50000 if i == 7 else 100250
                return res(dict(connection=dict(id=i, account_key=c['account_key'], currency='USD', status='active'),
                                summary=dict(balance=bal, equity=bal, fetched_at=now), server_time=now,
                                background_refresh=dict(enabled=True), positions=[], pending_orders=[],
                                freshness=dict(summary=fresh, positions=fresh, pending_orders=fresh, closed_positions=fresh),
                                history=dict(coverage_status='complete_for_requested_range', closed_entry_count=0, period_stats=dict(net_profit=0))))
            if path == base + '/trades':
                return res(dict(has_more=False, trades=[]))
        if path == '/extension/news':
            return res({'available': False})
        return res({}, 404)
