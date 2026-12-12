import 'package:flutter_bloc/flutter_bloc.dart';
import 'application_data.dart';

sealed class ReviewEvent {
  const ReviewEvent();
}

class ReviewRequested extends ReviewEvent {
  const ReviewRequested();
}

class DecisionSelected extends ReviewEvent {
  const DecisionSelected(this.decision);
  final ApplicationStatus? decision;
}

class DecisionConfirmed extends ReviewEvent {
  const DecisionConfirmed(this.decision, this.note);
  final ApplicationStatus decision;
  final String note;
}

class ReviewState {
  const ReviewState(
      {this.item, this.selected, this.saving = false, this.saved = false, this.error});
  final ReviewDetails? item;
  final ApplicationStatus? selected;
  final bool saving, saved;
  final String? error;
}

class ReviewBloc extends Bloc<ReviewEvent, ReviewState> {
  ReviewBloc(ApplicationApi api, String id) : super(const ReviewState()) {
    on<ReviewRequested>((_, emit) async {
      if (state.saving || state.saved) return;
      final ticket = ++_generation;
      emit(const ReviewState());
      try {
        final item = await api.details(id);
        if (!emit.isDone && ticket == _generation) emit(ReviewState(item: item));
      } catch (error) {
        if (!emit.isDone && ticket == _generation) emit(ReviewState(error: reviewError(error)));
      }
    });
    on<DecisionSelected>((event, emit) {
      if (state.saving || state.saved || state.error != null) return;
      emit(ReviewState(item: state.item, selected: event.decision));
    });
    on<DecisionConfirmed>((event, emit) async {
      final item = state.item;
      if (item == null ||
          state.saving ||
          state.saved ||
          state.error != null ||
          state.selected != event.decision ||
          !item.actions.contains(event.decision) ||
          (event.decision == ApplicationStatus.accepted && !item.places.available)) return;
      emit(ReviewState(item: item, selected: event.decision, saving: true));
      try {
        await api.decide(item, event.decision, event.note);
        if (!emit.isDone) emit(ReviewState(item: item, selected: event.decision, saved: true));
      } catch (error) {
        if (!emit.isDone) emit(ReviewState(item: item, error: reviewError(error)));
      }
    });
  }
  int _generation = 0;
}
