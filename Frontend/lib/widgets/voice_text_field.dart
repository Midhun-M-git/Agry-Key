import 'package:flutter/material.dart';
import '../services/tts_service.dart';
import '../services/mic_turn.dart';
import '../core/app_state.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

class VoiceTextField extends StatefulWidget {
  final TextEditingController controller;
  final String hintText;
  final ValueChanged<String>? onSubmitted;
  final ValueChanged<String>? onChanged;
  final ValueChanged<String>? onVoiceSubmitted;
  final bool searchAction;

  const VoiceTextField({
    super.key,
    required this.controller,
    required this.hintText,
    this.searchAction = false,
    this.onSubmitted,
    this.onVoiceSubmitted,
    this.onChanged,
  });

  @override
  State<VoiceTextField> createState() => _VoiceTextFieldState();
}

class _VoiceTextFieldState extends State<VoiceTextField> {
  late stt.SpeechToText speech;
  bool isListening = false;

  @override
  void initState() {
    super.initState();
    speech = stt.SpeechToText();
  }

  bool _starting = false;
  MicTurn? _turn;

  void _reset() {
    if (mounted && isListening) setState(() => isListening = false);
  }

  void _unavailable() {
    if (!mounted) return;
    _reset();
    final ml = Localizations.localeOf(context).languageCode == 'ml';
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
        content: Text(ml
            ? 'ശബ്ദം ലഭ്യമല്ല. ടൈപ്പ് ചെയ്ത് തുടരുക.'
            : 'Voice input unavailable. Type to continue.')));
  }

  Future<void> startListening() async {
    if (_starting) return;
    _starting = true;
    try {
      if (widget.onVoiceSubmitted != null) await TTSService.stop();
      if (!mounted) return;
      final available = await speech.initialize();
      if (!mounted) return;
      if (!available) {
        _unavailable();
        return;
      }
      final turn = _turn = MicTurn();
      turn.bind(speech, (error) {
        if (!mounted || _turn != turn) return;
        if (error == null) {
          _reset();
        } else {
          _unavailable();
        }
      });
      setState(() => isListening = true);
      await speech.listen(
        listenOptions:
            MicTurn.options(MicTurn.localeFor(AppState.selectedLanguage)),
        onResult: (result) {
          if (!mounted ||
              !turn.active ||
              ModalRoute.of(context)?.isCurrent != true) {
            return;
          }
          final text = result.recognizedWords;
          widget.controller.value = TextEditingValue(
              text: text,
              selection: TextSelection.collapsed(offset: text.length));
          widget.onChanged?.call(text);
          if (result.finalResult) {
            turn.close();
            _reset();
            if (text.trim().isNotEmpty &&
                ModalRoute.of(context)?.isCurrent == true) {
              widget.onVoiceSubmitted?.call(text);
            }
          }
        },
      );
    } catch (_) {
      _turn?.close();
      _unavailable();
    } finally {
      _starting = false;
    }
  }

  Future<void> stopListening() async {
    final turn = _turn;
    if (turn == null || !turn.active) {
      _reset();
      return;
    }
    try {
      await speech.stop();
    } catch (_) {
      _unavailable();
    } finally {
      if (identical(_turn, turn)) _reset();
    }
  }

  @override
  void dispose() {
    final active = _turn?.active == true;
    _turn?.close();
    if (active) speech.cancel().catchError((Object _) {});
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: widget.controller,
      textInputAction: widget.searchAction ? TextInputAction.search : null,
      onSubmitted: widget.onSubmitted,
      onChanged: widget.onChanged,
      style: const TextStyle(color: Color(0xFF15291E), fontSize: 14.5),
      decoration: InputDecoration(
        hintText: widget.hintText,
        prefixIcon: widget.searchAction
            ? IconButton(
                tooltip: Localizations.localeOf(context).languageCode == 'ml'
                    ? 'തിരയുക'
                    : 'Search',
                icon: const Icon(Icons.search),
                onPressed: isListening || widget.onSubmitted == null
                    ? null
                    : () {
                        FocusScope.of(context).unfocus();
                        widget.onSubmitted!(widget.controller.text);
                      },
              )
            : null,
        hintStyle: const TextStyle(color: Color(0xFF52665A), fontSize: 13.5),
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
        ),
        suffixIcon: IconButton(
          tooltip: Localizations.localeOf(context).languageCode == 'ml'
              ? (isListening ? 'നിർത്തുക' : 'പറയുക')
              : (isListening ? 'Stop listening' : 'Speak'),
          icon: Icon(
            isListening ? Icons.mic_off : Icons.mic,
            color: Colors.green,
          ),
          onPressed: () async {
            if (isListening) {
              await stopListening();
            } else {
              await startListening();
            }
          },
        ),
      ),
    );
  }
}
