import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import '../utils/localization.dart';
import '../core/app_state.dart';
import '../core/api_config.dart';
import '../services/tts_service.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import 'package:flutter_riverpod/flutter_riverpod.dart';

class AIAssistantScreen extends ConsumerStatefulWidget {
  final http.Client? client;
  final String? plantedCrop;
  final String? initialQuestion;
  final String? initialAnswer;
  const AIAssistantScreen(
      {super.key,
      this.client,
      this.plantedCrop,
      this.initialQuestion,
      this.initialAnswer});

  @override
  ConsumerState<AIAssistantScreen> createState() => _AIAssistantScreenState();
}

class _AIAssistantScreenState extends ConsumerState<AIAssistantScreen>
    with WidgetsBindingObserver {
  final TextEditingController questionController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  late stt.SpeechToText speech;
  bool isListening = false;
  bool _isLoading = false;

  final List<Map<String, dynamic>> _messages = [];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _client = widget.client ?? http.Client();
    speech = stt.SpeechToText();
    _welcome();
    if (widget.initialQuestion != null && widget.initialAnswer != null) {
      _messages.add({'isUser': true, 'text': widget.initialQuestion});
      _messages.add({'isUser': false, 'text': widget.initialAnswer});
      _speak = true;
      _scrollToBottom();
    }
  }

  bool _speak = false;
  bool _handsFree = false;
  int _micSession = 0;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden) {
      _endVoice();
    }
  }

  void _endVoice() {
    _micSession++;
    if (isListening) stopListening();
    if (_speak) TTSService.stop();
    setState(() {
      _handsFree = false;
      _speak = false;
    });
  }

  int _generation = 0;

  late final http.Client _client;

  void _welcome() {
    _messages.add({
      'isUser': false,
      'text': L10n.get(
          'Hi! What’s happening on your farm today? You can talk or type, and we’ll take it one step at a time.',
          'നമസ്കാരം! ഇന്ന് കൃഷിയിടത്തിൽ എന്തൊക്കെയുണ്ട്? സംസാരിക്കാം, അല്ലെങ്കിൽ എഴുതാം. നമുക്ക് ഒരുമിച്ച് നോക്കാം.')
    });
  }

  @override
  void dispose() {
    _generation++;
    WidgetsBinding.instance.removeObserver(this);
    if (widget.client == null) _client.close();
    if (isListening) speech.cancel();
    if (_speak) TTSService.stop();
    questionController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  Future<void> startListening() async {
    if (_isLoading || isListening) return;
    if (questionController.text.trim().isNotEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Send or clear your draft before speaking.')));
      return;
    }
    final session = ++_micSession;
    await TTSService.stop();
    if (!mounted || session != _micSession) return;
    try {
      final available = await speech.initialize(onStatus: (status) {
        if (mounted && (status == 'done' || status == 'notListening')) {
          setState(() => isListening = false);
        }
      }, onError: (_) {
        if (mounted) setState(() => isListening = false);
      });
      if (!mounted ||
          session != _micSession ||
          ModalRoute.of(context)?.isCurrent != true) return;
      if (!available) throw StateError('speech unavailable');
      setState(() {
        isListening = true;
        _speak = true;
      });
      final generation = ++_generation;

      await speech.listen(
          listenOptions: stt.SpeechListenOptions(
              localeId: TTSService.getLocaleForLanguage(AppState.language)
                  .replaceAll('-', '_')),
          onResult: (result) {
            if (!mounted || generation != _generation) return;
            questionController.text = result.recognizedWords;
            if (result.finalResult) {
              setState(() => isListening = false);
              _sendQuestion(result.recognizedWords);
            }
          });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        isListening = false;
        _handsFree = false;
      });
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Microphone unavailable. You can still type here.')));
    }
  }

  Future<void> stopListening() async {
    _generation++;
    await speech.cancel();
    if (mounted) setState(() => isListening = false);
  }

  Future<void> _sendQuestion(String text) async {
    final question = text.trim();
    if (question.isEmpty || _isLoading || isListening) return;
    final generation = ++_generation;
    final history =
        _messages.skip(1).where((m) => m['failed'] != true).toList();
    final recent =
        history.length > 10 ? history.sublist(history.length - 10) : history;
    questionController.clear();
    setState(() {
      _messages.add({'isUser': true, 'text': question});
      _isLoading = true;
    });
    _scrollToBottom();
    String answer;
    bool failed = false;
    try {
      final response = await _client
          .post(Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/chat'),
              headers: {'Content-Type': 'application/json'},
              body: jsonEncode({
                'question': question,
                'language': AppState.language,
                'district': AppState.activeFarm.district,
                'state': AppState.activeFarm.state,
                if (widget.plantedCrop != null &&
                    widget.plantedCrop!.length <= 120)
                  'planted_crop': widget.plantedCrop,
                'history': [
                  for (final m in recent)
                    {
                      'role': m['isUser'] == true ? 'user' : 'assistant',
                      'text': String.fromCharCodes(
                          (m['text'] as String).runes.take(4000))
                    }
                ]
              }))
          .timeout(const Duration(seconds: 30));
      if (response.statusCode != 200) throw StateError('chat unavailable');
      answer = (jsonDecode(utf8.decode(response.bodyBytes))['answer'] as String)
          .trim();
      if (answer.isEmpty) throw StateError('empty answer');
    } catch (_) {
      failed = true;
      answer = L10n.get(
          'I couldn’t connect. Your question is still here. Tap retry when you’re ready.',
          'ബന്ധപ്പെടാനായില്ല. ചോദ്യം ഇവിടെ തന്നെയുണ്ട്. വീണ്ടും ശ്രമിക്കൂ.');
    }
    if (!mounted || generation != _generation) return;
    setState(() {
      if (failed) _messages.last['failed'] = true;
      _messages.add({
        'isUser': false,
        'text': answer,
        'failed': failed,
        if (failed) 'retry': question
      });
      _isLoading = false;
    });
    _scrollToBottom();
    if (failed && _handsFree) _endVoice();
    if (_speak && !failed) {
      await TTSService.speak(answer, language: AppState.language);
      if (mounted &&
          generation == _generation &&
          _handsFree &&
          !TTSService.isMuted &&
          ModalRoute.of(context)?.isCurrent == true &&
          questionController.text.isEmpty &&
          WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
        await startListening();
      }
    }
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

  Widget _chatBubble(Map<String, dynamic> msg) {
    final isUser = msg['isUser'] as bool;
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 5),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        constraints:
            BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
        decoration: BoxDecoration(
          color: isUser ? Colors.green : Colors.white,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(16),
            topRight: const Radius.circular(16),
            bottomLeft: Radius.circular(isUser ? 16 : 4),
            bottomRight: Radius.circular(isUser ? 4 : 16),
          ),
          border: isUser ? null : Border.all(color: Colors.green.shade200),
          boxShadow: [
            BoxShadow(
                color: Colors.black.withValues(alpha: 0.05),
                blurRadius: 4,
                offset: const Offset(0, 2)),
          ],
        ),
        child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(msg['text'] as String,
                  style: TextStyle(
                      color: isUser ? Colors.white : Colors.black87,
                      fontSize: 15,
                      height: 1.4)),
              if (msg['retry'] != null)
                TextButton(
                    onPressed:
                        _isLoading ? null : () => _sendQuestion(msg['retry']),
                    child: const Text('Retry')),
            ]),
      ),
    );
  }

  Widget _quickChip(String title, String question) {
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ActionChip(
        backgroundColor: Colors.green.shade100,
        label: Text(title,
            style: TextStyle(color: Colors.green.shade900, fontSize: 13)),
        onPressed: () => _sendQuestion(question),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green,
        title: Text(
          L10n.get('AI Assistant', 'AI സഹായി', 'AI सहायक', 'AI உதவியாளர்'),
          style:
              const TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
              tooltip: 'Speak replies',
              icon: Icon(_speak ? Icons.volume_up : Icons.volume_off,
                  color: Colors.white),
              onPressed: () {
                setState(() => _speak = !_speak);
                if (!_speak) {
                  _handsFree = false;
                  TTSService.stop();
                }
              }),
          IconButton(
              icon: const Icon(Icons.delete_outline, color: Colors.white),
              tooltip: 'Clear chat',
              onPressed: () {
                _endVoice();
                questionController.clear();
                setState(() {
                  _generation++;
                  _isLoading = false;
                  _messages.clear();
                  _welcome();
                });
              }),
        ],
      ),
      body: Column(
        children: [
          SwitchListTile(
            dense: true,
            secondary: Icon(
                isListening ? Icons.mic : Icons.record_voice_over_outlined),
            title: Text(isListening
                ? L10n.get('Listening…', 'കേൾക്കുന്നു…')
                : L10n.get('Hands-free conversation', 'സംസാരിക്കാം')),
            subtitle: Text(L10n.get('Listen again after each spoken reply',
                'ഓരോ മറുപടിക്കു ശേഷവും വീണ്ടും കേൾക്കും')),
            value: _handsFree,
            onChanged: (value) {
              if (!value) {
                _endVoice();
                return;
              }
              if (TTSService.isMuted ||
                  _isLoading ||
                  questionController.text.isNotEmpty) {
                ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                    content: Text(
                        'Unmute audio and finish the current message first.')));
                return;
              }
              setState(() {
                _handsFree = true;
                _speak = true;
              });
              startListening();
            },
          ),
          // Quick action chips
          Container(
            color: Colors.green.shade50,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  _quickChip(
                    L10n.get('Weather', 'കാലാവസ്ഥ', 'मौसम', 'வானிலை'),
                    'Will it rain tomorrow in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my region'}?',
                  ),
                  _quickChip(
                    L10n.get('Market', 'വിപണി', 'बाज़ार', 'சந்தை'),
                    'What is the current mandi price for paddy in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my farm area'}?',
                  ),
                  _quickChip(
                    L10n.get('Crop', 'വിള', 'फसल', 'பயிர்'),
                    'What is the best crop to grow now in ${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'my farm area'}?',
                  ),
                  _quickChip(
                    L10n.get('Soil', 'മണ്ണ്', 'मिट्टी', 'மண்'),
                    'How do I improve soil health and reduce fertilizer costs?',
                  ),
                  _quickChip(
                    L10n.get('Schemes', 'പദ്ധതി', 'योजना', 'திட்டம்'),
                    'What government schemes am I eligible for as a farmer?',
                  ),
                ],
              ),
            ),
          ),

          // Chat messages
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.all(12),
              itemCount: _messages.length + (_isLoading ? 1 : 0),
              itemBuilder: (context, index) {
                if (_isLoading && index == _messages.length) {
                  return Align(
                    alignment: Alignment.centerLeft,
                    child: Container(
                      margin: const EdgeInsets.symmetric(vertical: 6),
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: Colors.green.shade200),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: Colors.green.shade700,
                            ),
                          ),
                          const SizedBox(width: 10),
                          Text(
                            L10n.get('Thinking...', 'ചിന്തിക്കുന്നു...',
                                'सोच रहा है...', 'யோசிக்கிறது...'),
                            style: TextStyle(
                                color: Colors.grey.shade600, fontSize: 14),
                          ),
                        ],
                      ),
                    ),
                  );
                }
                return _chatBubble(_messages[index]);
              },
            ),
          ),

          // Input area
          Container(
            color: Colors.white,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    readOnly: isListening,
                    controller: questionController,
                    maxLines: 2,
                    minLines: 1,
                    textInputAction: TextInputAction.send,
                    onSubmitted: _sendQuestion,
                    decoration: InputDecoration(
                      hintText: L10n.get(
                        'Ask your farming question...',
                        'നിങ്ങളുടെ ചോദ്യം ചോദിക്കൂ...',
                        'अपना सवाल पूछें...',
                        'உங்கள் கேள்வி கேளுங்கள்...',
                      ),
                      hintStyle:
                          TextStyle(color: Colors.grey.shade400, fontSize: 14),
                      prefixIcon: const Icon(Icons.chat_bubble_outline,
                          color: Colors.green),
                      filled: true,
                      fillColor: Colors.grey.shade50,
                      contentPadding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 10),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: BorderSide(color: Colors.green.shade200),
                      ),
                      enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: BorderSide(color: Colors.green.shade200),
                      ),
                      focusedBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide:
                            const BorderSide(color: Colors.green, width: 2),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                CircleAvatar(
                  backgroundColor:
                      isListening ? Colors.red : Colors.green.shade100,
                  child: IconButton(
                    icon: Icon(
                      isListening ? Icons.mic_off : Icons.mic,
                      color: isListening ? Colors.white : Colors.green,
                    ),
                    onPressed: () async {
                      if (isListening) {
                        _endVoice();
                      } else {
                        await startListening();
                      }
                    },
                  ),
                ),
                const SizedBox(width: 6),
                CircleAvatar(
                  backgroundColor: Colors.green,
                  child: IconButton(
                    icon: const Icon(Icons.send, color: Colors.white),
                    onPressed: _isLoading
                        ? null
                        : () => _sendQuestion(questionController.text),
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
