import 'dart:convert';
import 'package:http/http.dart' as http;

/// Decodes an HTTP JSON response body strictly as UTF-8 so Indic scripts
/// (Malayalam, Tamil, Hindi) never degrade into Latin-1 mojibake when
/// `Content-Type: application/json` omits an explicit charset parameter.
dynamic decodeJsonUtf8(http.Response response) =>
    jsonDecode(utf8.decode(response.bodyBytes));
