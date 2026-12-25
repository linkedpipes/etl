package com.linkedpipes.etl.rdf.utils;

import java.util.Calendar;
import java.util.GregorianCalendar;
import org.junit.jupiter.api.Assertions;
import org.junit.jupiter.api.Test;

public class RdfFormatterTest {

    @Test
    public void testXsdDate() {
        GregorianCalendar calendar = new GregorianCalendar();
        calendar.set(2010, 2, 30, 19, 30, 14);
        calendar.set(Calendar.MILLISECOND, 856);
        RdfFormatter format = new RdfFormatter();
        Assertions.assertEquals("2010-03-30T19:30:14.856", format.toXsdDate(calendar.getTime()));
    }

    @Test
    public void testXsdDateInFirstWeekOfNextYear() {
        GregorianCalendar calendar = new GregorianCalendar();
        calendar.set(2025, Calendar.DECEMBER, 30, 12, 0, 0);
        calendar.set(Calendar.MILLISECOND, 0);
        RdfFormatter format = new RdfFormatter();
        Assertions.assertEquals("2025-12-30T12:00:00.000", format.toXsdDate(calendar.getTime()));
    }
}
