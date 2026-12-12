import 'dart:convert';
import 'dart:math';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

String registrationKey() {
  final random = Random.secure();
  final bytes = List.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}

sealed class RegistrationEvent {
  const RegistrationEvent();
}

class IntakesRequested extends RegistrationEvent {
  const IntakesRequested();
}

class IntakeSelected extends RegistrationEvent {
  const IntakeSelected(this.item);
  final Map? item;
}

class AgreementChanged extends RegistrationEvent {
  const AgreementChanged({this.adult, this.consent});
  final bool? adult, consent;
}

class RegistrationSubmitted extends RegistrationEvent {
  const RegistrationSubmitted(this.first, this.last, this.phone);
  final String first, last, phone;
}

class ReturnToSurvey extends RegistrationEvent {
  const ReturnToSurvey();
}

class RegistrationState {
  const RegistrationState(
      {this.intakes = const [],
      this.selected,
      this.loading = false,
      this.sending = false,
      this.adult = false,
      this.consent = false,
      this.error,
      this.reference,
      this.returning = false});
  final List<dynamic> intakes;
  final Map? selected;
  final bool loading, sending, adult, consent, returning;
  final String? error, reference;
  RegistrationState copy(
          {bool? adult,
          bool? consent,
          bool sending = false,
          String? error,
          bool returning = false}) =>
      RegistrationState(
          intakes: intakes,
          selected: selected,
          adult: adult ?? this.adult,
          consent: consent ?? this.consent,
          sending: sending,
          error: error,
          returning: returning,
          reference: reference);
}

class RegistrationBloc extends Bloc<RegistrationEvent, RegistrationState> {
  String? _key, _lastBody;
  RegistrationBloc(ResearchRepository repo) : super(const RegistrationState()) {
    on<IntakesRequested>((_, emit) async {
      if (state.sending || state.loading || state.reference != null) return;
      emit(const RegistrationState(loading: true));
      try {
        final data = await repo.get('registration/intakes');
        if (!emit.isDone) emit(RegistrationState(intakes: data['items'] as List));
      } catch (_) {
        if (!emit.isDone)
          emit(const RegistrationState(
              error: 'Could not load available intakes. Please try again.'));
      }
    });
    on<IntakeSelected>((event, emit) {
      if (state.sending || state.loading || state.reference != null) return;
      emit(RegistrationState(intakes: state.intakes, selected: event.item));
    });
    on<AgreementChanged>((event, emit) {
      if (state.sending || state.selected == null || state.reference != null) return;
      emit(state.copy(adult: event.adult, consent: event.consent));
    });
    on<ReturnToSurvey>((_, emit) {
      if (!state.sending) emit(state.copy(returning: true));
    });
    on<RegistrationSubmitted>((event, emit) async {
      if (state.sending ||
          state.selected == null ||
          state.reference != null ||
          !state.adult ||
          !state.consent) return;
      final body = jsonEncode({
        'intake_id': state.selected!['id'],
        'first_name': event.first.trim(),
        'last_name': event.last.trim(),
        'phone': event.phone.trim(),
        'adult': state.adult,
        'consent': state.consent,
      });
      if (_lastBody != body) {
        _key = registrationKey();
        _lastBody = body;
      }
      emit(state.copy(sending: true));
      try {
        final reference = await repo.submitRegistration(body, _key!);
        _lastBody = null;
        _key = null;
        if (!emit.isDone) emit(RegistrationState(reference: reference));
      } catch (_) {
        if (!emit.isDone)
          emit(state.copy(
              error:
                  'Application not confirmed. Retry with the same details, or check whether the intake is still open.'));
      }
    });
  }
}
