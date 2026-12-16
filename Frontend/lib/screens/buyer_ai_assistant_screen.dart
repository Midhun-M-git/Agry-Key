import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../core/app_state.dart';
import '../utils/localization.dart';
import '../widgets/voice_text_field.dart';
import '../utils/http_json.dart';

class BuyerAIAssistantScreen extends ConsumerStatefulWidget {
  const BuyerAIAssistantScreen({super.key});

  @override
  _BuyerAIAssistantScreenState createState() => _BuyerAIAssistantScreenState();
}

class _BuyerAIAssistantScreenState extends ConsumerState<BuyerAIAssistantScreen> {
  final TextEditingController messageController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  bool _isLoading = false;

  final List<Map<String, dynamic>> messages = [
    {
      'isUser': false,
      'text': 'Hello! I am your AGRI KEY Buyer Assistant. Ask me about crops, farm produce prices, sourcing, quality grades, or agricultural market trends.',
    },
  ];

  @override
  void dispose() {
    messageController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  Future<void> sendMessage() async {
    final text = messageController.text.trim();
    if (text.isEmpty) return;
    messageController.clear();

    setState(() {
      messages.add({'isUser': true, 'text': text});
      _isLoading = true;
    });
    _scrollToBottom();

    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/chat');
      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'question': text,
          'state': AppState.userState.isNotEmpty ? AppState.userState : 'India',
          'district': AppState.userDistrict.isNotEmpty ? AppState.userDistrict : '',
          'language': 'en',
        }),
      ).timeout(const Duration(seconds: 20));

      if (!mounted) return;

      final answer = response.statusCode == 200
          ? (decodeJsonUtf8(response)['answer'] as String? ?? 'No answer received.')
          : 'The AI assistant is temporarily unavailable. Please try again shortly.';

      setState(() {
        messages.add({'isUser': false, 'text': answer});
        _isLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        messages.add({
          'isUser': false,
          'text': 'Unable to reach Agry-Key AI. Please check your internet connection.',
        });
        _isLoading = false;
      });
    }
    _scrollToBottom();
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Widget chatBubble({required bool isUser, required String text}) {
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 5),
      padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 12),
      constraints: BoxConstraints(
        maxWidth: MediaQuery.of(context).size.width * (isUser ? 0.78 : 0.76),
      ),
      decoration: BoxDecoration(
        gradient: isUser
            ? const LinearGradient(
                colors: [Color(0xFF142A20), Color(0xFF1E5638)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              )
            : null,
        color: isUser ? null : Colors.white,
        borderRadius: BorderRadius.only(
          topLeft: const Radius.circular(18),
          topRight: const Radius.circular(18),
          bottomLeft: Radius.circular(isUser ? 18 : 6),
          bottomRight: Radius.circular(isUser ? 6 : 18),
        ),
        border: isUser ? null : Border.all(color: const Color(0xFFD7E8DC)),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isUser ? 0.10 : 0.04),
            blurRadius: 8,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Text(
        text,
        style: TextStyle(
          color: isUser ? Colors.white : const Color(0xFF15291E),
          fontSize: 14.5,
          height: 1.45,
        ),
      ),
    );

    if (isUser) {
      return Align(alignment: Alignment.centerRight, child: bubble);
    }

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Container(
            width: 30,
            height: 30,
            margin: const EdgeInsets.only(right: 8, bottom: 6),
            decoration: BoxDecoration(
              color: const Color(0xFF12251D),
              borderRadius: BorderRadius.circular(10),
            ),
            child: const Icon(Icons.storefront_rounded,
                size: 16, color: Color(0xFFFFC107)),
          ),
          Flexible(child: bubble),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);

    return Scaffold(
      backgroundColor: const Color(0xFFF4F9F5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF12251D),
        foregroundColor: Colors.white,
        elevation: 0,
        title: Row(
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                color: const Color(0xFFFFC107),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.storefront_rounded,
                  size: 18, color: Color(0xFF12251D)),
            ),
            const SizedBox(width: 10),
            Text(
              L10n.get('AI Assistant', 'AI സഹായി', 'AI सहायक', 'AI உதவியாளர்'),
              style: const TextStyle(
                  color: Colors.white, fontSize: 16.5, fontWeight: FontWeight.w800),
            ),
          ],
        ),
      ),
      body: Column(
        children: [
          Container(
            width: double.infinity,
            margin: const EdgeInsets.fromLTRB(12, 10, 12, 4),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: const Color(0xFFDCE9DF)),
            ),
            child: Row(
              children: [
                const Icon(Icons.auto_awesome,
                    size: 17, color: Color(0xFF1B5E20)),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    L10n.get(
                      'Ask about crops, prices, sourcing, or farming.',
                      'വിളകൾ, വിലകൾ, ഉറവിടം എന്നിവ ചോദിക്കൂ.',
                      'फसल, मूल्य, सोर्सिंग के बारे में पूछें।',
                      'பயிர்கள், விலைகள், ஆதாரம் பற்றி கேளுங்கள்.',
                    ),
                    style: const TextStyle(
                      fontWeight: FontWeight.w600,
                      fontSize: 13,
                      color: Color(0xFF203A2D),
                    ),
                  ),
                ),
              ],
            ),
          ),

          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
              itemCount: messages.length + (_isLoading ? 1 : 0),
              itemBuilder: (context, index) {
                if (_isLoading && index == messages.length) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Container(
                        width: 30,
                        height: 30,
                        margin: const EdgeInsets.only(right: 8, bottom: 6),
                        decoration: BoxDecoration(
                          color: const Color(0xFF12251D),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: const Icon(Icons.storefront_rounded,
                            size: 16, color: Color(0xFFFFC107)),
                      ),
                      Container(
                        margin: const EdgeInsets.symmetric(vertical: 5),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: const Color(0xFFD7E8DC)),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(
                                  strokeWidth: 2, color: Color(0xFF1B5E20)),
                            ),
                            const SizedBox(width: 10),
                            Text('Thinking...',
                                style: const TextStyle(
                                    color: Color(0xFF203A2D), fontSize: 13.5)),
                          ],
                        ),
                      ),
                    ],
                  );
                }
                final msg = messages[index];
                return chatBubble(isUser: msg['isUser'] as bool, text: msg['text'] as String);
              },
            ),
          ),

          Container(
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
            decoration: BoxDecoration(
              color: Colors.white,
              border: const Border(top: BorderSide(color: Color(0xFFE0EDE4))),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.04),
                  blurRadius: 10,
                  offset: const Offset(0, -3),
                ),
              ],
            ),
            child: Row(
              children: [
                Expanded(
                  child: VoiceTextField(
                    controller: messageController,
                    hintText: L10n.get(
                      'Ask something...',
                      'ചോദിക്കൂ...',
                      'कुछ पूछें...',
                      'ஏதாவது கேளுங்கள்...',
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                CircleAvatar(
                  backgroundColor: const Color(0xFF12251D),
                  child: IconButton(
                    onPressed: _isLoading ? null : sendMessage,
                    icon: const Icon(Icons.send, color: Colors.white),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}