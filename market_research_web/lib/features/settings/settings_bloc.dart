import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

enum Catalog { courses, intakes }

sealed class SettingsEvent {
  const SettingsEvent();
}

class SettingsRequested extends SettingsEvent {
  const SettingsRequested();
}

class SettingsSaved extends SettingsEvent {
  const SettingsSaved(this.payload, {this.id});
  final Map<String, dynamic> payload;
  final String? id;
}

class SettingsState {
  const SettingsState(
      {this.items = const [], this.courses = const [], this.busy = false, this.error});
  final List<dynamic> items, courses;
  final bool busy;
  final String? error;
}

class SettingsBloc extends Bloc<SettingsEvent, SettingsState> {
  SettingsBloc(this.repo, this.catalog) : super(const SettingsState()) {
    on<SettingsEvent>(_handle);
  }
  final ResearchRepository repo;
  final Catalog catalog;
  Future<void> _handle(SettingsEvent event, Emitter<SettingsState> emit) async {
    if (state.busy) return;
    final previous = state;
    final intakes = catalog == Catalog.intakes;
    final endpoint = intakes ? 'registration/admin/intakes' : 'course-catalog';
    emit(SettingsState(items: previous.items, courses: previous.courses, busy: true));
    if (event is SettingsSaved) {
      try {
        await repo.saveSettings(endpoint, event.payload, id: event.id);
      } catch (error) {
        if (emit.isDone) return;
        final denied = error is ResearchFailure && (error.status == 401 || error.status == 403);
        final message = denied
            ? 'Sign in again to save changes.'
            : !intakes
                ? 'Could not save course. Check the name, topics and active status.'
                : error is ResearchFailure && error.status == 409
                    ? 'Capacity must cover all accepted places.'
                    : 'Could not save intake. Check the dates, fee and capacity.';
        emit(SettingsState(
            items: denied ? const [] : previous.items,
            courses: denied ? const [] : previous.courses,
            error: message));
        return;
      }
    }
    if (emit.isDone) return;
    try {
      final results =
          await Future.wait([repo.get(endpoint), if (intakes) repo.get('course-catalog')]);
      if (emit.isDone) return;
      emit(SettingsState(
          items: results.first['items'] as List,
          courses: intakes ? results.last['items'] as List : const []));
    } catch (_) {
      if (!emit.isDone)
        emit(SettingsState(
            error: event is SettingsSaved
                ? 'Saved. Refresh to see the updated list.'
                : intakes
                    ? 'Could not load registration intakes.'
                    : 'Could not load course settings.'));
    }
  }
}

sealed class EditorEvent {
  const EditorEvent();
}

class VisibilityChanged extends EditorEvent {
  const VisibilityChanged(this.enabled);
  final bool enabled;
}

class CourseSelected extends EditorEvent {
  const CourseSelected(this.course);
  final String? course;
}

class PreviewChanged extends EditorEvent {
  const PreviewChanged(this.preview);
  final bool preview;
}

typedef EditorState = ({bool enabled, String? course, bool preview});

class EditorBloc extends Bloc<EditorEvent, EditorState> {
  EditorBloc({required bool enabled, String? course})
      : super((enabled: enabled, course: course, preview: false)) {
    on<VisibilityChanged>(
        (e, emit) => emit((enabled: e.enabled, course: state.course, preview: state.preview)));
    on<CourseSelected>(
        (e, emit) => emit((enabled: state.enabled, course: e.course, preview: state.preview)));
    on<PreviewChanged>(
        (e, emit) => emit((enabled: state.enabled, course: state.course, preview: e.preview)));
  }
}
