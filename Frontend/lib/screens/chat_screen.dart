import 'package:flutter/material.dart';
import '../core/app_state.dart';
import '../services/ai_service.dart';
import '../widgets/voice_text_field.dart';

class ChatScreen extends StatefulWidget {
  final String? peerName;
  final String? peerRole;

  const ChatScreen({
    super.key,
    this.peerName,
    this.peerRole,
  });

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final TextEditingController messageController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  late String _peerName;
  late String _peerRole;
  bool _isTyping = false;

  late List<Map<String, dynamic>> messages;

  @override
  void initState() {
    super.initState();
    _peerName = widget.peerName ?? "Agry-Key AI";
    _peerRole = widget.peerRole ?? "AI assistant — not a government officer";

    messages = [
      {"message": "Ask a farm question. I will use the available Agry-Key data and tell you when it is missing.", "isMe": false},
    ];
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

  Future<void> sendMessage([String? presetText]) async {
    final text = presetText ?? messageController.text.trim();
    if (text.isEmpty) return;

    setState(() {
      messages.add({
        "message": text,
        "isMe": true,
      });
      _isTyping = true;
    });

    if (presetText == null) {
      messageController.clear();
    }
    _scrollToBottom();

    final place = AppState.advisoryLocation;
    final hasFix = place.latitude != 0 && place.longitude != 0;
    final reply = await AIService.askQuestion(
      question: text,
      state: place.state,
      district: place.district,
      language: AppState.language,
      latitude: hasFix ? place.latitude : null,
      longitude: hasFix ? place.longitude : null,
    );
    if (!mounted) return;
    setState(() {
      _isTyping = false;
      messages.add({"message": reply, "isMe": false});
    });
    _scrollToBottom();
  }

  @override
  void dispose() {
    messageController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(_peerName, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
            Text(_peerRole, style: const TextStyle(fontSize: 11, color: Colors.white70)),
          ],
        ),
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
      ),
      body: Column(
        children: [
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.all(12),
              itemCount: messages.length,
              itemBuilder: (context, index) {
                final isMe = messages[index]["isMe"];
                return Align(
                  alignment: isMe ? Alignment.centerRight : Alignment.centerLeft,
                  child: Container(
                    margin: const EdgeInsets.symmetric(vertical: 4),
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    constraints: const BoxConstraints(maxWidth: 290),
                    decoration: BoxDecoration(
                      color: isMe ? Colors.green.shade700 : Colors.grey.shade200,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      messages[index]["message"],
                      style: TextStyle(
                        color: isMe ? Colors.white : const Color(0xFF15291E),
                        fontSize: 14.5,
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          if (_isTyping)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  "$_peerName is responding...",
                  style: TextStyle(fontSize: 12, fontStyle: FontStyle.italic, color: Colors.grey.shade600),
                ),
              ),
            ),
          Container(
            padding: const EdgeInsets.all(10),
            color: Colors.white,
            child: SafeArea(
              child: Row(
                children: [
                  Expanded(
                    child: VoiceTextField(
                      controller: messageController,
                      hintText: "Type or speak agronomy query...",
                    ),
                  ),
                  const SizedBox(width: 8),
                  CircleAvatar(
                    backgroundColor: Colors.green,
                    child: IconButton(
                      icon: const Icon(Icons.send, color: Colors.white),
                      onPressed: () => sendMessage(),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
