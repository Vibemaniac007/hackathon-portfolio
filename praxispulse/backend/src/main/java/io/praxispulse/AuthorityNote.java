package io.praxispulse;

import io.quarkus.hibernate.orm.panache.PanacheEntity;
import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Table;

import java.time.Instant;

/** A free-text message from a practice to the Authority (dashboard notification area). */
@Entity
@Table(name = "authority_note")
public class AuthorityNote extends PanacheEntity {

    @Column(nullable = false, length = 200)
    public String practiceName;

    @Column(nullable = false, length = 1000)
    public String text;

    @Column(nullable = false)
    public Instant sentAt = Instant.now();

    @Column(nullable = false)
    public boolean readByAuthority;
}
