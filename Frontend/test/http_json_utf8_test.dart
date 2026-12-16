import 'dart:convert';
import 'package:agrikey/utils/http_json.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

void main() {
  test('decodeJsonUtf8 preserves Malayalam without charset=utf-8 header', () {
    const sample = {'answer': 'പാലക്കാട് വാഴ വില ₹4500', 'city': 'തൃശ്ശൂർ'};
    final response = http.Response.bytes(
      utf8.encode(jsonEncode(sample)),
      200,
      headers: {'content-type': 'application/json'},
    );

    final decoded = decodeJsonUtf8(response) as Map<String, dynamic>;
    expect(decoded['answer'], 'പാലക്കാട് വാഴ വില ₹4500');
    expect(decoded['city'], 'തൃശ്ശൂർ');
  });

  test('decodeJsonUtf8 decodes JSON arrays cleanly', () {
    const sample = [
      {'name': 'നെല്ല്'},
      {'name': 'തെങ്ങ്'},
    ];
    final response = http.Response.bytes(
      utf8.encode(jsonEncode(sample)),
      200,
      headers: {'content-type': 'application/json'},
    );

    final decoded = decodeJsonUtf8(response) as List<dynamic>;
    expect(decoded.length, 2);
    expect((decoded[0] as Map<String, dynamic>)['name'], 'നെല്ല്');
  });
}
