import io
import hashlib
import socket
import ssl
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from trainer.adapters import API, APIError
from trainer.catalog import ROOT


class APITests(unittest.TestCase):
    def test_official_max_root_is_loaded_with_verification_enabled(self):
        pem=(ROOT/'assets/certs/russian_trusted_root_ca.pem').read_text()
        der=ssl.PEM_cert_to_DER_cert(pem)
        self.assertEqual(hashlib.sha256(der).hexdigest(),
                         'd26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31')
        api=API('max','test-token')
        self.assertIn(der,api.context.get_ca_certs(binary_form=True))
        self.assertTrue(api.context.check_hostname)
        self.assertEqual(api.context.verify_mode,ssl.CERT_REQUIRED)

    def test_extra_max_root_does_not_change_telegram_trust(self):
        with patch('trainer.adapters.ssl.create_default_context') as factory:
            API('telegram','test-token')
            factory.return_value.load_verify_locations.assert_not_called()

    def test_custom_ca_supplements_max_root(self):
        with patch('trainer.adapters.ssl.create_default_context') as factory:
            API('max','test-token',ca='operator-ca.pem')
            calls=factory.return_value.load_verify_locations.call_args_list
            self.assertEqual(len(calls),2)
            self.assertTrue(calls[0].kwargs['cafile'].endswith('russian_trusted_root_ca.pem'))
            self.assertEqual(calls[1].kwargs,{'cafile':'operator-ca.pem'})

    def test_failures_distinguish_tls_dns_timeout_and_http_without_secrets(self):
        token='private-test-token'
        api=API('telegram',token)
        cases=[
            (URLError(ssl.SSLCertVerificationError(1,token)), 'TLS:'),
            (ssl.SSLError(token), 'TLS:'),
            (URLError(socket.gaierror(-2,token)), 'DNS:'),
            (URLError(TimeoutError(token)), 'Тайм-аут:'),
            (ConnectionRefusedError(token), 'Сеть:'),
            (HTTPError('https://api.telegram.org/bot'+token,401,token,{},None),'HTTP 401'),
            (URLError(token),'Сеть:'),
        ]
        for exc,expected in cases:
            with self.subTest(expected=expected), patch('trainer.adapters.urlopen',side_effect=exc):
                with self.assertRaises(APIError) as caught:
                    api.call('GET','getMe')
                self.assertIn(expected,str(caught.exception))
                self.assertNotIn(token,str(caught.exception))

    def test_malformed_json_and_unexpected_shape_report_api_error(self):
        api=API('max','test-token')
        for body,expected in [(b'<html>gateway failure</html>','JSON'),(b'[]','JSON-объект')]:
            with self.subTest(body=body), patch('trainer.adapters.urlopen',return_value=io.BytesIO(body)):
                with self.assertRaisesRegex(APIError,expected):
                    api.call('GET','me')

    def test_successful_response_and_context_are_preserved(self):
        api=API('max','test-token')
        with patch('trainer.adapters.urlopen',return_value=io.BytesIO(b'{"user_id":123}')) as request:
            self.assertEqual(api.call('GET','me'),{'user_id':123})
            self.assertIs(request.call_args.kwargs['context'],api.context)
            self.assertEqual(request.call_args.args[0].get_header('Authorization'),'test-token')


if __name__=='__main__': unittest.main()
