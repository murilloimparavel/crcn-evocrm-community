#!/usr/bin/env python3
"""Synthetic in-network runtime probe. Mock AI/postback; no LLM or customer calls."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
import urllib.request
import uuid

calls, replies = [], []
DEBOUNCE_SECONDS = 60
DEDUP_OBSERVATION_SECONDS = 65


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def make_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_POST(self):
        value = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/a2a/mock':
            calls.append(value)
            body = {'jsonrpc': '2.0', 'result': {'artifacts': [{'parts': [{'type': 'text', 'text': 'synthetic QA response'}]}]}}
        elif self.path == '/postback':
            replies.append(value)
            body = {'status': 'sent'}
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


def main():
    # Synthetic traffic must resolve directly on the staging network.
    opener = make_opener()
    server = ThreadingHTTPServer(('0.0.0.0', 18999), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ids = [str(uuid.uuid4()) for _ in range(3)]
    contact, conversation = int(time.time() * 1000), int(time.time() * 1000) + 1
    messages = ['Quero valores', '5 adultos', 'Entrada 20/11 e saída 23/11']
    events = []
    try:
        for identifier, text in zip(ids, messages):
            event = {'agent_bot_id': 'synthetic-qa', 'contact_id': contact, 'conversation_id': conversation,
                     'message_id': identifier, 'message_content': text, 'api_key': 'synthetic-only',
                     'outgoing_url': 'http://evocrm_processor:18999/a2a/mock',
                     # Keep enough room for serialized requests even when staging is
                     # under load; the assertion covers aggregation, not a 2s SLA.
                     'postback_url': 'http://evocrm_processor:18999/postback', 'bot_config': {'debounce_time': DEBOUNCE_SECONDS}}
            events.append(event)
        def send(event):
            request = urllib.request.Request('http://evocrm_bot_runtime:8080/events', data=json.dumps(event).encode(),
                headers={'Content-Type': 'application/json', 'X-Bot-Runtime-Secret': os.environ['QA_BOT_SECRET']})
            with opener.open(request, timeout=10) as result:
                if result.status != 202:
                    raise RuntimeError('Runtime did not durably accept QA event')
        for event in events:
            send(event)
        send(events[-1])
        deadline = time.monotonic() + 75
        while not replies and time.monotonic() < deadline:
            time.sleep(0.1)
        if len(calls) != 1 or len(replies) != 1:
            raise RuntimeError('Burst/dedup failed')
        request = calls[0]['params']['message']
        text = '\n\n'.join(p.get('text', '') for p in request['parts'])
        if not all(value in text for value in messages):
            # Synthetic fixture only: report fact-presence flags, never request
            # bodies, credentials, or real CRM identifiers in operational logs.
            present = [value in text for value in messages]
            raise RuntimeError('Synthetic batch aggregation mismatch: ' + json.dumps({
                'facts_present': present, 'parts': len(request.get('parts', [])),
                'message_chars': len(text), 'source_ids': len(calls[0].get('params', {}).get('sourceMessageIds', []))}))
        batch = request.get('messageId', '')
        delivery_id = replies[0].get('runtime_delivery_id', '')
        if not batch.startswith('debounce:') or not delivery_id.startswith(batch + ':'):
            raise RuntimeError('Message provenance/dispatch ID mismatch: ' + json.dumps({
                'batch_id_present': bool(batch), 'batch_id_is_debounce': batch.startswith('debounce:'),
                'delivery_prefix_matches': delivery_id.startswith(batch + ':')}))
        send(events[-1])
        time.sleep(DEDUP_OBSERVATION_SECONDS)
        if len(calls) != 1 or len(replies) != 1:
            raise RuntimeError('Completed event was processed again')
        print(json.dumps({'synthetic_runtime_probe': True, 'all_three_facts_preserved': True,
                          'dedup_verified': True, 'ai_calls': len(calls), 'postbacks': len(replies)}))
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
