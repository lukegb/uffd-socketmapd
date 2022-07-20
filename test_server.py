import unittest

from server import *

class TestNetstring(unittest.TestCase):
	def test_encode_netstring(self):
		self.assertEqual(encode_netstring('hello world!'), b'12:hello world!,')
		self.assertEqual(encode_netstring(''), b'0:,')
		self.assertEqual(encode_netstring('ä'), b'2:\xc3\xa4,')

	def test_decode_netstring(self):
		self.assertEqual(decode_netstring(b'12:hello world!,'), ('hello world!', b''))
		self.assertEqual(decode_netstring(b'0:,'), ('', b''))
		self.assertEqual(decode_netstring(b'2:\xc3\xa4,'), ('ä', b''))
		self.assertEqual(decode_netstring(b'12:hello world!,REST:THAT,CONTAINS,A,COLON'), ('hello world!', b'REST:THAT,CONTAINS,A,COLON'))
		with self.assertRaises(ValueError):
			decode_netstring(b'')
		with self.assertRaises(ValueError):
			decode_netstring(b'12:')
		with self.assertRaises(ValueError):
			decode_netstring(b'hello world!,') # missing length and colon
		with self.assertRaises(ValueError):
			decode_netstring(b':hello world!,') # invalid length
		with self.assertRaises(ValueError):
			decode_netstring(b'12:hello ,') # str too short
		with self.assertRaises(ValueError):
			decode_netstring(b'12:hello world!') # final comma missing

	def test_is_netstring_complete(self):
		self.assertTrue(is_netstring_complete(b'12:hello world!,'))
		self.assertTrue(is_netstring_complete(b'0:,'))
		self.assertTrue(is_netstring_complete(b'2:\xc3\xa4,'))
		self.assertTrue(is_netstring_complete(b'12:hello world!,REST:THAT,CONTAINS,A,COLON'))
		self.assertFalse(is_netstring_complete(b''))
		self.assertFalse(is_netstring_complete(b'12:'))
		self.assertFalse(is_netstring_complete(b'12:hello '))
		self.assertFalse(is_netstring_complete(b'12:hello ,'))
		self.assertFalse(is_netstring_complete(b'12:hello world!'))
		with self.assertRaises(ValueError):
			decode_netstring(b'hello world!,') # missing length and colon
		with self.assertRaises(ValueError):
			decode_netstring(b':hello world!,') # invalid length

class MockConnection:
	def __init__(self, data, chunksize):
		self.data = data
		self.chunksize = chunksize
		self.sent = b''

	def recv(self, length):
		length = min(length, self.chunksize)
		chunk = self.data[:length]
		self.data = self.data[length:]
		return chunk
		
	def sendall(self, data):
		self.sent += data

	def close(self):
		pass

class UffdAPIMock:
	def __init__(self, aliases=None, remailer_map=None):
		self.aliases = aliases or {}
		self.remailer_map = remailer_map or {}

	def get_aliases(self, mail_address):
		return self.aliases.get(mail_address, [])

	def resolve_remailer(self, orig_address):
		return self.remailer_map.get(orig_address, None)

class TestSocketmapsRequestHandler(unittest.TestCase):
	def test_handle_virtual(self):
		api = UffdAPIMock(aliases={
			'test@example.com': ['test-dest@example.com'],
			'space test@example.com': ['space test dest@example.com'],
			'multitest@example.com': ['test1@example.com', 'test2@example.com'],
			'@example.com': ['catchall@example.com'],
			'user-only': ['user-only@example.com'],
			'test+ext@example.com': ['test-ext@example.com'],
			'ext@example.com': ['ext+ext@example.com'],
		})
		RequestHandler = make_requesthandler(api)
		request = b'24:virtual test@example.com,'
		response = b'24:OK test-dest@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)
		conn = MockConnection(request, 1)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)
		conn = MockConnection(request, 15)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'30:virtual space test@example.com,'
		response = b'30:OK space test dest@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'29:virtual multitest@example.com,'
		response = b'38:OK test1@example.com,test2@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'32:virtual doesnotexist@example.com,'
		response = b'23:OK catchall@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'29:virtual user-only@example.com,'
		response = b'24:OK user-only@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'28:virtual test+ext@example.com,'
		response = b'23:OK test-ext@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'27:virtual ext+ext@example.com,'
		response = b'26:OK ext+ext+ext@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'27:virtual foo@bar.example.com,'
		response = b'9:NOTFOUND ,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'0:,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertIn(b'PERM ', conn.sent)

	def test_handle_remailer(self):
		api = UffdAPIMock(remailer_map={
			'v1-23-testuser@remailer.example.com': 'testuser@example.com',
			'v1-23-testadmin@remailer.example.com': 'testadmin@example.com',
		})
		RequestHandler = make_requesthandler(api)

		request = b'54:remailer_canonical v1-23-testuser@remailer.example.com,'
		response = b'23:OK testuser@example.com,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'56:remailer_canonical v1-42-not-a-user@remailer.example.com,'
		response = b'9:NOTFOUND ,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)

		request = b'35:remailer_canonical test@example.com,'
		response = b'9:NOTFOUND ,'
		conn = MockConnection(request, 4096)
		RequestHandler(conn, '', None).handle()
		self.assertEqual(conn.sent, response)
