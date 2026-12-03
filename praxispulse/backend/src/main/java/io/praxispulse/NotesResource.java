package io.praxispulse;

import io.praxispulse.api.NotesApi;
import io.praxispulse.api.model.PracticeNote;
import io.praxispulse.api.model.PracticeNoteRequest;
import jakarta.transaction.Transactional;
import jakarta.ws.rs.NotFoundException;
import jakarta.ws.rs.core.Response;

import java.time.Instant;
import java.util.List;

/**
 * Practice → Authority messages (contracts/openapi.yaml, tag "notes").
 * shortcut: like the other practice endpoints, identity is the X-Practice-Name header until tokens exist.
 */
public class NotesResource implements NotesApi {

    @Override
    @Transactional
    public Response sendPracticeNote(String header, PracticeNoteRequest request) {
        AuthorityNote n = new AuthorityNote();
        n.practiceName = Input.practiceHeader(header);
        n.text = Input.text(request.getText(), "text", 1000, true);
        n.sentAt = Instant.now();
        n.persist();
        return Response.status(Response.Status.CREATED).entity(dto(n)).build();
    }

    @Override
    public Response listOwnPracticeNotes(String header) {
        String practice = Input.practiceHeader(header);
        List<AuthorityNote> own = AuthorityNote.list("practiceName = ?1 order by sentAt desc", practice);
        return Response.ok(own.stream().map(NotesResource::dto).toList()).build();
    }

    @Override
    public Response listAuthorityNotes(Instant since) {
        List<AuthorityNote> all = since == null ? AuthorityNote.list("order by sentAt desc") : AuthorityNote.list("sentAt > ?1 order by sentAt desc", since);
        return Response.ok(all.stream().map(NotesResource::dto).toList()).build();
    }

    @Override
    @Transactional
    public Response markAuthorityNoteRead(String rawId) {
        Long id = PracticeMessageResource.parseId(rawId);
        AuthorityNote n = id == null ? null : AuthorityNote.findById(id);
        if (n == null) {
            throw new NotFoundException();
        }
        n.readByAuthority = true;
        return Response.noContent().build();
    }

    static PracticeNote dto(AuthorityNote n) {
        return new PracticeNote().id(String.valueOf(n.id)).practiceName(n.practiceName).text(n.text).sentAt(n.sentAt).read(n.readByAuthority);
    }
}
